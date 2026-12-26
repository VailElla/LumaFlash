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
        versionCode = 1
        versionName = "1.0.0"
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

// Changing the optional local archive must invalidate the JVM test result.
tasks.withType<Test>().configureEach {
    inputs.files("src/main/AndroidManifest.xml", "src/main/res/values/strings.xml", "src/main/res/xml/usb_device_filter.xml")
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
