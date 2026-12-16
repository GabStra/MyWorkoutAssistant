plugins {
    id("com.android.library")
    id("org.jetbrains.kotlin.plugin.compose")
}

java {
    toolchain { languageVersion.set(JavaLanguageVersion.of(21)) }
}

kotlin {
    jvmToolchain(21)
}

android {
    namespace = "com.gabstra.myworkoutassistant.motionrenderer"
    compileSdk {
        version = release(37) { minorApiLevel = 1 }
    }

    defaultConfig {
        minSdk = 34
    }

    buildFeatures {
        compose = true
        buildConfig = false
    }

    sourceSets {
        named("main") {
            kotlin.directories.add("src/main/java")
        }
    }
}

dependencies {
    implementation(project(":shared"))
    testImplementation("junit:junit:4.13.2")

    val composeBom = platform("androidx.compose:compose-bom:2026.09.00")
    implementation(composeBom)

    implementation("androidx.compose.foundation:foundation")
    implementation("androidx.compose.ui:ui")
    implementation("androidx.compose.ui:ui-tooling-preview")
    implementation("com.google.android.filament:filament-android:1.81.2")
    implementation("com.google.code.gson:gson:2.15.0")
}
