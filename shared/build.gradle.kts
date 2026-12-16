import java.security.MessageDigest

plugins {
    id("com.android.library")
    id("com.google.devtools.ksp")
    id("org.jetbrains.kotlin.plugin.compose")
}

ksp {
    arg("room.generateKotlin", "true")
}


java {
    toolchain { languageVersion.set(JavaLanguageVersion.of(21)) }
}

kotlin {
    jvmToolchain(21)
}

// Cache validity follows sync semantics, not a version name, Git SHA or APK install path.
// Include persisted models, migrations, codecs, validators, both ends of the protocol and
// dependency/optimizer inputs. Resource-only and app presentation changes don't invalidate it.
val syncInputs = rootProject.fileTree(".") {
    include("shared/src/main/java/**/*.kt", "shared/src/main/java/**/*.java")
    exclude("shared/src/main/java/**/composables/**", "**/SyncPhaseLabel.kt")
    for (module in listOf("mobile", "wearos")) {
        include("$module/src/main/java/**/sync/**/*.kt", "$module/src/main/java/**/DataLayerListenerService.kt")
    }
    include("build.gradle.kts", "*/build.gradle.kts", "gradle/libs.versions.toml",
        "gradle/wrapper/gradle-wrapper.properties", "*.pro", "*/proguard-rules.pro", "*/consumer-rules.pro")
}
val syncContract = MessageDigest.getInstance("SHA-256").run {
    val inputs = syncInputs.files.sortedBy { it.relativeTo(rootDir).invariantSeparatorsPath }
    check(inputs.any { it.name == "SyncProof.kt" } && inputs.count { it.name == "DataLayerListenerService.kt" } >= 2)
    for (input in inputs) {
        update(input.relativeTo(rootDir).invariantSeparatorsPath.toByteArray())
        update(0.toByte())
        update(MessageDigest.getInstance("SHA-256").digest(input.readText().replace("\r\n", "\n").toByteArray()))
    }
    digest().joinToString("") { "%02x".format(it) }
}

android {
    buildFeatures { buildConfig = true }
    namespace = "com.gabstra.myworkoutassistant.shared"
    compileSdk {
        version = release(37) { minorApiLevel = 1 }
    }

    defaultConfig {
        minSdk = 30
        buildConfigField("String", "SYNC_CONTRACT", "\"$syncContract\"")
        consumerProguardFiles("consumer-rules.pro")
    }

    buildTypes {
        release {
            isMinifyEnabled = false
            proguardFiles(
                getDefaultProguardFile("proguard-android-optimize.txt"),
                "proguard-rules.pro",
                rootProject.file("proguard-gson-reflection.pro")
            )
        }
    }

    sourceSets {
        named("main") {
            kotlin.directories.add("src/main/java")
        }
        named("debug") {
            kotlin.directories.add("src/debug/java")
        }
        named("release") {
            kotlin.directories.add("src/release/java")
        }
        named("androidTest") {
            kotlin.directories.add("src/androidTest/java")
        }
        named("test") {
            kotlin.directories.add("src/test/java")
        }
    }
}



dependencies {
    implementation("androidx.compose.runtime:runtime")
    debugImplementation("androidx.compose.ui:ui-tooling-preview:1.13.1")
    implementation("androidx.compose.ui:ui-graphics:1.13.1")
    implementation("androidx.compose.ui:ui-text:1.13.1")
    implementation("androidx.core:core-ktx:1.19.1")
    implementation("com.google.code.gson:gson:2.15.0")
    implementation("androidx.lifecycle:lifecycle-viewmodel-ktx:2.11.1")
    implementation("org.jetbrains.kotlinx:kotlinx-coroutines-core:1.11.0")

    ksp("androidx.room:room-compiler:2.8.5")
    implementation("androidx.room:room-ktx:2.8.5")

    // Test dependencies
    testImplementation("junit:junit:4.13.2")
    testImplementation("androidx.room:room-testing:2.8.5")
    testImplementation("org.jetbrains.kotlinx:kotlinx-coroutines-test:1.11.0")
    testImplementation("androidx.test:core:1.7.0")
    testImplementation("androidx.arch.core:core-testing:2.2.0")
    testImplementation("org.robolectric:robolectric:4.18.1")
}
