import java.security.MessageDigest

plugins {
    id("com.android.application")
    id("org.jetbrains.kotlin.android")
}

android {
    namespace = "io.github.vailella.lumaflash.flasher"
    compileSdk = 34

    defaultConfig {
        applicationId = "io.github.vailella.lumaflash.flasher"
        minSdk = 26
        targetSdk = 34
        versionCode = 4
        versionName = "2026.12.28.1"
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

// Only a byte-for-byte copy of the published change package may ship offline.
// A verified device input or an archive of complete images must never be added.
val changePack = rootProject.file("../changes/LumaFlash-2026.12.28.1.zip")
if (changePack.isFile) {
    val stageChanges by tasks.registering(Sync::class) {
        inputs.file(changePack)
        from(changePack)
        into(layout.buildDirectory.dir("verified-changes"))
        doFirst {
            check(changePack.length() in 1..(32 * 1024 * 1024L))
            val digest = MessageDigest.getInstance("SHA-256").digest(changePack.readBytes())
                .joinToString("") { "%02x".format(it) }
            check(digest == "94acb68f5875c54527a9c19651d6803ee8507a8c7ec61c5b465939c92c197cdd") {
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
    providers.environmentVariable("LUMAFLASH_TEST_ARCHIVE").orNull?.let { archive ->
        inputs.file(archive).withPathSensitivity(PathSensitivity.NONE)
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
