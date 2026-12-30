plugins {
    id("com.android.application")
    id("org.jetbrains.kotlin.android")
    id("com.chaquo.python")
}

android {
    namespace = "io.github.shengmojiaogexing.openflashtrigger"
    compileSdk = 34
    sourceSets.getByName("main").java.srcDir("../../android_shared/src/main/kotlin")
    sourceSets.getByName("test").java.srcDir("../../android_shared/src/test/kotlin")

    // Shared byte vectors are test-only and must never ship with the app.
    sourceSets.getByName("test").resources.srcDir("../../tests/vectors")

    defaultConfig {
        applicationId = "io.github.shengmojiaogexing.openflashtrigger"
        minSdk = 26
        targetSdk = 34
        versionCode = 15
        versionName = "4.3.0"

        ndk {
            abiFilters += listOf("arm64-v8a")
        }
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

chaquopy {
    defaultConfig {
        version = "3.12"
        buildPython(providers.gradleProperty("buildPython").orElse(
            providers.environmentVariable("PYTHON").orElse(
                if (System.getProperty("os.name").startsWith("Windows")) "py" else "python3.12"
            )
        ).get())
    }
}

tasks.withType<Test>().configureEach {
    for (name in listOf("LUMAFLASH_V100_IMAGE", "LUMAFLASH_V100_PREVIOUS")) {
        providers.environmentVariable(name).orNull?.let { inputs.file(it).withPathSensitivity(PathSensitivity.NONE) }
    }
    providers.environmentVariable("LUMAFLASH_V100_INPUTS").orNull?.let {
        inputs.files(fileTree(it) { include("devices/v100*/firmware/*.bin") }).withPathSensitivity(PathSensitivity.RELATIVE)
    }
}

dependencies {
    implementation("androidx.core:core-ktx:1.13.1")
    implementation("androidx.appcompat:appcompat:1.7.0")
    implementation("com.google.android.material:material:1.12.0")
    testImplementation("junit:junit:4.13.2")
}
