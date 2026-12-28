package io.github.vailella.lumaflash.flasher

import java.io.File
import java.security.cert.CertificateFactory

/** Source replay using historic signed APKs; no Android UI, installation, or network. */
fun main(args: Array<String>) {
    require(args.size == 10)
    val (index, assets, cache, cert) = args.take(4)
    val (current, version, tag, mode) = args.slice(4..7)
    val (installedCode, stagedCode) = args.takeLast(2).map(String::toLong)
    val packageName = "io.github.vailella.lumaflash.flasher"
    val signer = File(cert).inputStream().use {
        CertificateFactory.getInstance("X.509").generateCertificate(it).publicKey
    }
    val manifest = "LumaFlash-updates.json"
    val name = "LumaFlash-$version-Android.apk"
    val prefix = "https://github.com/VailElla/LumaFlash/releases/download/$tag/"
    val listing = "https://api.github.com/repos/VailElla/LumaFlash/releases?per_page=30"
    val calls = mutableListOf<String>()
    check(!File(cache).exists())
    val client = AppUpdates(File(cache), current, signer) { uri, consume ->
        val url = uri.toString()
        calls.add(url)
        when (url) {
            listing -> File(index).inputStream().use(consume)
            prefix + manifest -> File(assets, manifest).inputStream().use(consume)
            prefix + name -> {
                if (mode == "corrupt") {
                    val data = File(assets, name).readBytes()
                    data[data.lastIndex] = (data.last().toInt() xor 1).toByte()
                    data.inputStream().use(consume)
                } else File(assets, name).inputStream().use(consume)
            }
            else -> error("Unexpected offline update path: $url")
        }
    }
    if (mode == "corrupt") {
        check(runCatching { client.prepare() }.isFailure)
        check(calls == listOf(listing, prefix + manifest, prefix + name))
        check(File(cache).listFiles().orEmpty().isEmpty())
        println("Android altered payload rejected under historic installed APK certificate")
        return
    }
    val result = client.prepare()
    if (mode == "expect-none") {
        check(result == null && calls == listOf(listing))
        println("Historic Android source ignored a unified-only listing")
        return
    }
    check(mode == "stage")
    check(calls == listOf(listing, prefix + manifest, prefix + name))
    check(result != null && result.version == version)
    result.checkFile(client.file(result))
    // These identities were obtained with Android SDK app/certificate inspection
    // from the exact signed historical archives, not supplied by a network row.
    val identity = File(cert).readText()
    result.checkIdentity(AppIdentity(packageName, current, installedCode, identity),
                         AppIdentity(packageName, version, stagedCode, identity))
    println("Android source staged $tag ${client.file(result).length()} bytes; target=$version; no install")
}
