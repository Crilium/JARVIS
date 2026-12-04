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
        versionCode = 1
        versionName = "0.1.0"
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
