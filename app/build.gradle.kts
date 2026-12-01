plugins {
    alias(libs.plugins.android.application)
    alias(libs.plugins.kotlin.android)
}

if (file("google-services.json").isFile) {
    apply(plugin = "com.google.gms.google-services")
}

val ackApiKey = providers.gradleProperty("BAYAN_ACK_API_KEY")
    .orElse(providers.environmentVariable("BAYAN_ACK_API_KEY"))
    .getOrElse("bayan-sensor-key-2026")

android {
    namespace = "com.example.myapplication"
    compileSdk = 35

    defaultConfig {
        applicationId = "com.cs312.lab2.alerts"
        minSdk = 26
        targetSdk = 35
        versionCode = 1
        versionName = "1.0"

        testInstrumentationRunner = "androidx.test.runner.AndroidJUnitRunner"
        val escapedKey = ackApiKey.replace("\\", "\\\\").replace("\"", "\\\"")
        require(ackApiKey.isNotBlank() && ackApiKey.none { it.isISOControl() }) { "Invalid BAYAN_ACK_API_KEY" }
        buildConfigField("String", "BAYAN_ACK_API_KEY", "\"$escapedKey\"")
    }

    buildFeatures { buildConfig = true }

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
        sourceCompatibility = JavaVersion.VERSION_11
        targetCompatibility = JavaVersion.VERSION_11
    }
}

kotlin {
    compilerOptions {
        jvmTarget = org.jetbrains.kotlin.gradle.dsl.JvmTarget.JVM_11
    }
}

dependencies {
    implementation(libs.androidx.activity.ktx)
    implementation(libs.androidx.appcompat)
    implementation(libs.androidx.constraintlayout)
    implementation(libs.androidx.core.ktx)
    implementation(libs.material)
    testImplementation(libs.junit)
    androidTestImplementation(libs.androidx.espresso.core)
    androidTestImplementation(libs.androidx.junit)
    implementation(platform("com.google.firebase:firebase-bom:33.0.0"))
    implementation("com.google.firebase:firebase-messaging")
    implementation("com.google.firebase:firebase-analytics")
    // Retrofit removed — all networking uses HttpURLConnection via AlertApiClient
    implementation("androidx.cardview:cardview:1.0.0")
}
