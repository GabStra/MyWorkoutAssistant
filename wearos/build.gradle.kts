plugins {
    id("com.android.application")
    id("org.jetbrains.kotlin.plugin.compose")
}

java {
    toolchain { languageVersion.set(JavaLanguageVersion.of(21)) }
}

kotlin {
    jvmToolchain(21)
}

val appVersionCode = rootProject.extra["appVersionCode"] as Int
val appVersionName = rootProject.extra["appVersionName"] as String
val releaseStoreFile = rootProject.extra["releaseStoreFile"] as String
val releaseStorePassword = rootProject.extra["releaseStorePassword"] as String
val releaseKeyAlias = rootProject.extra["releaseKeyAlias"] as String
val releaseKeyPassword = rootProject.extra["releaseKeyPassword"] as String
val hasReleaseSigning = rootProject.extra["hasReleaseSigning"] as Boolean
val e2eTestBuildType = providers.gradleProperty("e2eTestBuildType").orElse("debug").get()

val isReleaseBuild = gradle.startParameter.taskNames.any { taskName ->
    taskName.contains("Release", ignoreCase = true)
}
val isCiBuild = providers.environmentVariable("CI").orElse("false").get().equals("true", ignoreCase = true)
val shouldRunReleaseLint = isReleaseBuild || isCiBuild
val shouldRunReleaseOptimizations = isReleaseBuild || isCiBuild
if (isReleaseBuild && !hasReleaseSigning) {
    throw GradleException(
        "Missing release signing configuration. Provide keystore.properties or MWA_* env vars."
    )
}

android {
    signingConfigs {
        if (hasReleaseSigning) {
            create("release") {
                storeFile = file(releaseStoreFile)
                storePassword = releaseStorePassword
                keyAlias = releaseKeyAlias
                keyPassword = releaseKeyPassword
            }
        }
    }
    namespace = "com.gabstra.myworkoutassistant"
    compileSdk {
        version = release(37) { minorApiLevel = 1 }
    }
    testBuildType = e2eTestBuildType

    defaultConfig {
        applicationId = "com.gabstra.myworkoutassistant"
        minSdk = 34
        // Must stay 35: Samsung Health raw trackers flip from BODY_SENSORS to an
        // unobtainable Samsung privileged permission when the app targets SDK 36
        // on an API 36 device, which kills the Samsung sensor path
        // (see repository/SamsungSensorDataRepository.kt).
        targetSdk = 35
        versionCode = appVersionCode
        versionName = appVersionName
        testInstrumentationRunner = "androidx.test.runner.AndroidJUnitRunner"
        vectorDrawables {
            useSupportLibrary = true
        }
    }

    buildTypes {
        release {
            if (e2eTestBuildType == "release" && providers.gradleProperty("isolatedSyncE2e").orNull == "true") {
                applicationIdSuffix = ".syncsafe"
            }
            isMinifyEnabled = shouldRunReleaseOptimizations
            isShrinkResources = shouldRunReleaseOptimizations
            proguardFiles(
                getDefaultProguardFile("proguard-android-optimize.txt"),
                "proguard-rules.pro",
                rootProject.file("proguard-gson-reflection.pro")
            )
            if (e2eTestBuildType == "release") {
                proguardFile("proguard-release-e2e.pro")
            }
            testProguardFiles(rootProject.file("proguard-android-test.pro"))
            if (hasReleaseSigning) {
                signingConfig = signingConfigs.getByName("release")
            }
        }
        getByName("debug") {
            // Explicit opt-in keeps cross-device fixture data separate from the user's app.
            applicationIdSuffix = if (providers.gradleProperty("isolatedTimedE2e").orNull == "true") ".timedtest" else if (providers.gradleProperty("isolatedSyncE2e").orNull == "true") ".syncsafe" else ".debug"
            versionNameSuffix = "-debug"
        }
    }
    compileOptions {
        isCoreLibraryDesugaringEnabled = true
    }
    buildFeatures {
        compose = true
        buildConfig = false
    }
    lint {
        checkReleaseBuilds = shouldRunReleaseLint
    }
    packaging {
        resources {
            excludes += "/META-INF/{AL2.0,LGPL2.1}"
        }
    }

    testOptions {
        unitTests {
            // Robolectric renders the real Compose previews from the `main` source set,
            // so android resources and the merged manifest must be on the unit-test classpath.
            isIncludeAndroidResources = true
            // scripts/render_wear_previews.ps1 forks one short-lived JVM per render batch (and
            // one inventory JVM). On Windows the commit limit is physical RAM when no page file
            // is configured, so the JVM's ergonomic initial heap (1/64 of RAM, ~1.5 GB here) can
            // fail to commit even while physical RAM is free. That is a commit/reservation
            // failure, not a shortage of the configured max heap. The preview runner alone opts
            // into a small explicit initial heap; normal unit-test runs keep the JVM defaults.
            val previewRunner = providers.gradleProperty("wearPreviewRunner").orNull == "true"
            all {
                it.maxHeapSize = "4096m"
                if (previewRunner) {
                    it.minHeapSize = "256m"
                }
                // Optional preview-id substring filter used by scripts/render_wear_previews.ps1
                // to run the smallest representative render first.
                it.systemProperty(
                    "wearPreviewFilter",
                    providers.gradleProperty("wearPreviewFilter").orElse("").get()
                )
                // Robolectric resolves its android-all jar through ~/.m2 by default. In a
                // restricted sandbox that directory is not writable, so use an explicit
                // offline dependency directory when one is configured/provided.
                val robolectricDependencyDir = providers.gradleProperty("robolectricDependencyDir").orNull
                    ?: rootProject.file(".sandbox-gradle-home/robolectric-deps")
                        .takeIf { directory -> directory.isDirectory }
                        ?.absolutePath
                if (robolectricDependencyDir != null) {
                    it.systemProperty("robolectric.offline", "true")
                    it.systemProperty("robolectric.dependency.dir", robolectricDependencyDir)
                }
            }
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
            if (e2eTestBuildType == "release" && providers.gradleProperty("isolatedSyncE2e").orNull == "true") {
                manifest.srcFile("src/isolatedSyncRelease/AndroidManifest.xml")
            }
        }
        named("androidTest") {
            kotlin.directories.add("src/androidTest/java")
            assets.directories.add(rootProject.file("testdata/e2e-movement-assets").path)
            assets.directories.add(file("src/main/res/raw").path)
        }
        named("test") {
            kotlin.directories.add("src/test/java")
        }
    }
}

dependencies {
    implementation("androidx.fragment:fragment:1.9.1")
    implementation(project(":shared"))
    implementation(project(":motion-renderer"))
    implementation("androidx.wear.compose:compose-material-core:1.7.2")
    implementation("androidx.navigation:navigation-compose:2.10.2")
    implementation("androidx.compose.ui:ui-graphics:1.13.1")

    // Compose BOM (don't specify versions for androidx.compose.* artifacts)
    val composeBom = platform("androidx.compose:compose-bom:2026.09.00")
    @Suppress("AvoidDuplicateDependencies") // Required in a separate Gradle configuration.
    implementation(composeBom)
    @Suppress("AvoidDuplicateDependencies") // Required in a separate Gradle configuration.
    testImplementation(composeBom)
    @Suppress("AvoidDuplicateDependencies") // Required in a separate Gradle configuration.
    androidTestImplementation(composeBom)

    implementation("androidx.compose.material3:material3")

    // Compose UI
    implementation("androidx.compose.foundation:foundation")
    implementation("androidx.compose.material:material-icons-extended")
    implementation("androidx.compose.ui:ui-text-google-fonts")
    @Suppress("AvoidDuplicateDependencies") // Required in a separate Gradle configuration.
    androidTestImplementation("androidx.compose.ui:ui-test-junit4")
    @Suppress("AvoidDuplicateDependencies") // Required in a separate Gradle configuration.
    debugImplementation("androidx.compose.ui:ui-tooling")
    debugImplementation("androidx.compose.ui:ui-test-manifest")
    if (e2eTestBuildType == "release" && providers.gradleProperty("isolatedSyncE2e").orNull == "true") {
        add("releaseImplementation", "androidx.compose.ui:ui-test-manifest")
    }

    // Wear Compose
    implementation("androidx.wear.compose:compose-material3:1.7.2")
    implementation("androidx.wear.compose:compose-navigation:1.7.2")
    implementation("androidx.wear.compose:compose-ui-tooling:1.7.2")
    implementation("androidx.wear.compose:compose-foundation:1.7.2")

    // AndroidX / Google
    implementation("androidx.core:core-ktx:1.19.1")
    // Installs the bundled library baseline profiles at startup; without it a fresh debug APK
    // runs interpreted and cold start on older watches costs seconds.
    implementation("androidx.profileinstaller:profileinstaller:1.4.1")
    implementation("androidx.lifecycle:lifecycle-process:2.11.1")
    implementation("androidx.activity:activity-compose:1.13.0")
    implementation("androidx.concurrent:concurrent-futures-ktx:1.3.0")
    implementation("androidx.health:health-services-client:1.1.0")
    implementation("androidx.work:work-runtime-ktx:2.12.0")
    implementation("com.google.accompanist:accompanist-permissions:0.37.3")
    implementation("androidx.wear:wear-tooling-preview:1.0.0")
    implementation("androidx.wear:wear-ongoing:1.1.1")
    implementation("androidx.wear.watchface:watchface-complications-data-source:1.3.0")
    implementation("com.google.android.gms:play-services-wearable:20.0.1")
    //Horologist
    implementation("com.google.android.horologist:horologist-datalayer:0.8.2-alpha")
    implementation("com.google.android.horologist:horologist-datalayer-watch:0.8.2-alpha")
    implementation("com.google.android.horologist:horologist-composables:0.8.2-alpha")
    implementation("com.google.android.horologist:horologist-compose-layout:0.8.2-alpha")

    // Data / utils
    implementation("androidx.room:room-ktx:2.8.5")
    implementation("com.google.guava:guava:33.8.0-android")
    implementation("com.google.code.gson:gson:2.15.0")

    // Polar SDK + Rx
    implementation("com.github.polarofficial:polar-ble-sdk:8.6.0-java17")
    implementation("io.reactivex.rxjava3:rxjava:3.1.12")
    implementation("io.reactivex.rxjava3:rxandroid:3.0.2")
    // Bridges Polar SDK 8's coroutines Flow streaming into the existing RxJava pipeline.
    implementation("org.jetbrains.kotlinx:kotlinx-coroutines-rx3:1.11.0")

    // Desugaring
    coreLibraryDesugaring("com.android.tools:desugar_jdk_libs:2.1.5")

    // Misc
    implementation("com.github.kevinnzou:compose-progressindicator:1.0.0")
    implementation("dev.shreyaspatil:capturable:3.0.1")
    // Test
    testImplementation("junit:junit:4.13.2")
    testImplementation("org.mockito:mockito-core:5.25.0")
    testImplementation("org.jetbrains.kotlinx:kotlinx-coroutines-test:1.11.0")
    testImplementation("io.mockk:mockk:1.14.13")
    testImplementation("androidx.arch.core:core-testing:2.2.0")
    testImplementation("org.robolectric:robolectric:4.18.1")
    testImplementation("com.google.truth:truth:1.4.5")
    // Batch rendering of the real @Preview annotations (test-only; no production dependency):
    // ComposablePreviewScanner discovers previews in `main`, Roborazzi renders them with
    // Robolectric native graphics and writes one PNG per preview/device variant.
    testImplementation("io.github.takahirom.roborazzi:roborazzi:1.81.0")
    testImplementation("io.github.takahirom.roborazzi:roborazzi-compose:1.81.0")
    testImplementation("io.github.takahirom.roborazzi:roborazzi-compose-preview-scanner-support:1.81.0")
    testImplementation("io.github.sergio-sastre.ComposablePreviewScanner:android:0.11.1")
    @Suppress("AvoidDuplicateDependencies") // Required in a separate Gradle configuration.
    testImplementation("androidx.compose.ui:ui-test-junit4")
    @Suppress("AvoidDuplicateDependencies") // Required in a separate Gradle configuration.
    testImplementation("androidx.compose.ui:ui-tooling")
    // Instrumented / E2E Android tests
    androidTestImplementation("androidx.test:runner:1.7.0")
    androidTestImplementation("androidx.test:rules:1.7.0")
    androidTestImplementation("androidx.test:core:1.7.0")
    androidTestImplementation("androidx.test.ext:junit:1.3.0")
    androidTestImplementation("androidx.test.uiautomator:uiautomator:2.4.1")
    androidTestImplementation(kotlin("stdlib"))
}
