import java.security.MessageDigest
import groovy.json.JsonSlurper

plugins {
    id("com.android.application")
    id("org.jetbrains.kotlin.android")
}

val releaseRecord = JsonSlurper().parse(rootProject.file("../scripts/firmware/release.json")) as Map<*, *>
val calendarVersion = releaseRecord["version"] as String
val calendarParts = calendarVersion.split(".").map { it.toInt() }
val revision = calendarParts.getOrElse(3) { 0 }
require(revision in 0..999)
val releaseCode = ((calendarParts[0] % 100 * 100 + calendarParts[1]) * 100 + calendarParts[2]) * 1000 + revision

android {
    namespace = "io.github.vailella.lumaflash.flasher"
    compileSdk = 34
    sourceSets.getByName("main").java.srcDir("../../android_shared/src/main/kotlin")
    sourceSets.getByName("test").java.srcDir("../../android_shared/src/test/kotlin")

    defaultConfig {
        applicationId = "io.github.vailella.lumaflash.flasher"
        minSdk = 26
        targetSdk = 34
        versionCode = releaseCode
        versionName = calendarVersion
    }

    buildFeatures {
        buildConfig = true
    }

    buildTypes {
        release {
            isMinifyEnabled = false
            proguardFiles(
                getDefaultProguardFile("proguard-android-optimize.txt"),
                "proguard-rules.pro"
            )
        }
    }

    compileOptions {
        sourceCompatibility = JavaVersion.VERSION_17
        targetCompatibility = JavaVersion.VERSION_17
    }
    kotlinOptions {
        jvmTarget = "17"
    }
}

// Package only the shared language catalog. No WebView or separate Android copy.
val stageMessages by tasks.registering(Sync::class) {
    from(rootProject.file("../studio/static/messages.json"))
    into(layout.buildDirectory.dir("studio-messages"))
}
android.sourceSets["main"].assets.srcDir(layout.buildDirectory.dir("studio-messages"))
tasks.named("preBuild") { dependsOn(stageMessages) }

// Only explicit, pinned release files may ship. Never add the changes directory.
val libraryPin = rootProject.file("../studio/firmware_library.json")
val librarySpec = JsonSlurper().parse(libraryPin) as Map<*, *>
val libraryVersion = librarySpec["version"] as String
val fullPack = rootProject.file("../changes/LumaFlash-Firmware-$libraryVersion.zip")
val sourcePack = rootProject.file("../changes/LumaFlash-Sources-$libraryVersion.zip")
if (fullPack.isFile || providers.gradleProperty("offlineLibrary").isPresent) {
    val stageLibrary by tasks.registering(Sync::class) {
        inputs.files(libraryPin, fullPack, sourcePack)
        from(libraryPin, fullPack, sourcePack)
        into(layout.buildDirectory.dir("verified-library"))
        doFirst {
            for ((file, size, hash) in listOf(
                Triple(fullPack, "size", "sha256"), Triple(sourcePack, "sourceSize", "sourceSha256")
            )) {
                check(file.isFile && file.length() in 1..(32 * 1024 * 1024L) &&
                    file.length() == (librarySpec[size] as Number).toLong())
                val digest = MessageDigest.getInstance("SHA-256").digest(file.readBytes())
                    .joinToString("") { "%02x".format(it) }
                check(digest == librarySpec[hash]) { "Unrecognized firmware library resource" }
            }
        }
    }
    android.sourceSets["main"].assets.srcDir(layout.buildDirectory.dir("verified-library"))
    tasks.named("preBuild") { dependsOn(stageLibrary) }
}

val changePack = rootProject.file("../changes/LumaFlash-26.12.29.4.zip")
if (changePack.isFile) {
    val stageChanges by tasks.registering(Sync::class) {
        inputs.file(changePack)
        from(changePack)
        into(layout.buildDirectory.dir("verified-changes"))
        doFirst {
            check(changePack.length() in 1..(32 * 1024 * 1024L))
            val digest = MessageDigest.getInstance("SHA-256").digest(changePack.readBytes())
                .joinToString("") { "%02x".format(it) }
            check(digest == "2dbed3d6fc6c8360928dc16112025599cef305b29428ac129f7b7e36c9289e44") {
                "Unrecognized change package"
            }
        }
    }
    android.sourceSets["main"].assets.srcDir(layout.buildDirectory.dir("verified-changes"))
    tasks.named("preBuild") { dependsOn(stageChanges) }
}

// Changing the optional local archive must invalidate the JVM test result.
tasks.withType<Test>().configureEach {
    inputs.files("src/main/AndroidManifest.xml", "src/main/res/values/strings.xml", "src/main/res/xml/usb_device_filter.xml")
    inputs.file("src/main/res/xml/app_update_paths.xml")
    inputs.file("src/main/res/values-zh/strings.xml")
    inputs.file(rootProject.file("../studio/static/messages.json"))
    providers.environmentVariable("LUMAFLASH_TEST_ARCHIVE").orNull?.let { archive ->
        inputs.file(archive).withPathSensitivity(PathSensitivity.NONE)
    }
    providers.environmentVariable("LUMAFLASH_FULL_TREE").orNull?.let { tree ->
        inputs.dir(tree).withPathSensitivity(PathSensitivity.RELATIVE)
    }
    providers.environmentVariable("LUMAFLASH_LEGACY_MANIFEST").orNull?.let { reference ->
        inputs.file(reference).withPathSensitivity(PathSensitivity.NONE)
    }
    providers.environmentVariable("LUMAFLASH_LIBRARY_TEST").orNull?.let { fixture ->
        inputs.dir(fixture).withPathSensitivity(PathSensitivity.RELATIVE)
    }
}

tasks.withType<Test>().configureEach {
    val files = listOf("LUMAFLASH_V100_IMAGE", "LUMAFLASH_V100_PREVIOUS", "LUMAFLASH_V100_PATCH_INPUT") +
        "CNSFO".map { "LUMAFLASH_V100_RESTORE_$it" }
    for (name in files) {
        providers.environmentVariable(name).orNull?.let { inputs.file(it).withPathSensitivity(PathSensitivity.NONE) }
    }
}

dependencies {
    implementation("androidx.core:core-ktx:1.13.1")
    implementation("androidx.appcompat:appcompat:1.7.0")
    implementation("com.google.android.material:material:1.12.0")
    testImplementation("junit:junit:4.13.2")
    // JVM tests need an implementation of Android's built-in org.json API.
    testImplementation("org.json:json:20160810")
}
