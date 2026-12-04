plugins {
    id("com.android.application")
    id("org.jetbrains.kotlin.android")
}

android {
    namespace = "app.crilium.jarvis"
    compileSdk = 35
    defaultConfig {
        applicationId = "app.crilium.jarvis"
        minSdk = 26
        targetSdk = 35
        versionCode = 2
        versionName = "0.2.1"
    }
    // Release signing: the key lives only in GitHub's secrets (see android/README.md).
    // Without those settings, a release build is simply left unsigned.
    val keystore = System.getenv("ANDROID_KEYSTORE_PATH")
    signingConfigs {
        create("release") {
            if (keystore != null) {
                storeFile = file(keystore)
                storePassword = System.getenv("ANDROID_KEYSTORE_PASSWORD")
                keyAlias = System.getenv("ANDROID_KEY_ALIAS")
                keyPassword = System.getenv("ANDROID_KEY_PASSWORD")
            }
        }
    }
    buildTypes {
        release {
            if (keystore != null) signingConfig = signingConfigs.getByName("release")
        }
    }
    compileOptions {
        sourceCompatibility = JavaVersion.VERSION_17
        targetCompatibility = JavaVersion.VERSION_17
    }
    kotlinOptions { jvmTarget = "17" }
}
dependencies {
    // Google's ready-made QR scanner (opens its own camera screen; needs Google Play services)
    implementation("com.google.android.gms:play-services-code-scanner:16.1.0")
}
