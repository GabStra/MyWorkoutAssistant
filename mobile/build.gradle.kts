plugins {
    id("org.jetbrains.kotlin.plugin.compose")
    id("com.android.application")
    id("com.google.devtools.ksp")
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
        targetSdk = 37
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
            if (e2eTestBuildType == "release" && providers.gradleProperty("isolatedSyncE2e").orNull == "true") {
                proguardFile("proguard-release-e2e.pro")
            }
            testProguardFiles(rootProject.file("proguard-android-test.pro"))
            if (hasReleaseSigning) {
                signingConfig = signingConfigs.getByName("release")
            }
        }
        getByName("debug") {
            // Explicit opt-in keeps cross-device fixture data separate from the user's app.
            applicationIdSuffix = if (providers.gradleProperty("isolatedSyncE2e").orNull == "true") ".syncsafe" else ".debug"
            versionNameSuffix = "-debug"
        }
    }

    compileOptions {
        isCoreLibraryDesugaringEnabled = true
    }

    buildFeatures {
        compose = true
        buildConfig = false
        aidl = true
    }
    lint {
        checkReleaseBuilds = shouldRunReleaseLint
    }
    packaging {
        resources {
            excludes += "/META-INF/{AL2.0,LGPL2.1}"
            excludes += "META-INF/DEPENDENCIES"
        }
    }

    testOptions {
        unitTests {
            isIncludeAndroidResources = true
            all {
                it.maxHeapSize = "4096m"
                it.inputs.property("phonePreviewFilter", providers.environmentVariable("PHONE_PREVIEW_FILTER").orElse(""))
                val dependencyDir = rootProject.file(".sandbox-gradle-home/robolectric-deps")
                if (dependencyDir.isDirectory) {
                    it.systemProperty("robolectric.offline", "true")
                    it.systemProperty("robolectric.dependency.dir", dependencyDir.absolutePath)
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
        }
        named("androidTest") {
            kotlin.directories.add("src/androidTest/java")
            assets.directories.add(rootProject.file("testdata/e2e-movement-assets").path)
        }
        named("test") {
            kotlin.directories.add("src/test/java")
        }
    }
}

dependencies {
    implementation(project(":shared"))
    implementation(project(":motion-renderer"))
    implementation("androidx.documentfile:documentfile:1.1.0")

    // Compose BOM (Sep 2026)
    val composeBom = platform("androidx.compose:compose-bom:2026.09.00")
    @Suppress("AvoidDuplicateDependencies") // Required in a separate Gradle configuration.
    implementation(composeBom)
    @Suppress("AvoidDuplicateDependencies") // Required in a separate Gradle configuration.
    testImplementation(composeBom)
    @Suppress("AvoidDuplicateDependencies") // Required in a separate Gradle configuration.
    androidTestImplementation(composeBom)

    // Jetpack Compose (BOM-managed; no versions)
    implementation("androidx.compose.ui:ui")
    implementation("androidx.compose.foundation:foundation")
    implementation("androidx.compose.material3:material3")                    // Material 3
    implementation("androidx.compose.material3:material3-window-size-class") // Material 3 adaptive
    implementation("androidx.compose.material:material-icons-extended")
    implementation("androidx.compose.ui:ui-tooling-preview")
    implementation("androidx.wear:wear-tooling-preview:1.0.0") // for Wear preview in PageMuscles
    @Suppress("AvoidDuplicateDependencies") // Required in a separate Gradle configuration.
    debugImplementation("androidx.compose.ui:ui-tooling")
    debugImplementation("androidx.compose.ui:ui-test-manifest")
    if (e2eTestBuildType == "release" && providers.gradleProperty("isolatedSyncE2e").orNull == "true") {
        add("releaseImplementation", "androidx.compose.ui:ui-test-manifest")
    }
    @Suppress("AvoidDuplicateDependencies") // Required in a separate Gradle configuration.
    androidTestImplementation("androidx.compose.ui:ui-test-junit4")

    // Navigation
    implementation("androidx.navigation:navigation-compose:2.10.2")

    // AndroidX core
    implementation("androidx.core:core-ktx:1.19.1")
    // Installs the bundled library baseline profiles at startup, so a fresh installation is not
    // interpreted on the first launches.
    implementation("androidx.profileinstaller:profileinstaller:1.4.1")
    implementation("androidx.activity:activity-compose:1.13.0")
    // Keep concurrent-futures aligned with the AndroidTest graph, which includes AndroidX Test 1.3.
    implementation("androidx.concurrent:concurrent-futures:1.3.0")
    implementation("androidx.concurrent:concurrent-futures-ktx:1.3.0")
    implementation("androidx.work:work-runtime-ktx:2.12.0")

    // Lifecycle
    implementation("androidx.lifecycle:lifecycle-runtime-ktx:2.11.1")
    implementation("androidx.lifecycle:lifecycle-runtime-compose:2.11.1")
    implementation("androidx.lifecycle:lifecycle-viewmodel-ktx:2.11.1")
    implementation("androidx.lifecycle:lifecycle-viewmodel-compose:2.11.1")

    // Google / Wear
    implementation("com.google.android.gms:play-services-wearable:20.0.1")
    implementation("com.google.android.horologist:horologist-datalayer:0.7.15")
    implementation("com.google.android.horologist:horologist-datalayer-phone:0.7.15")

    // Accompanist (permissions only; system UI controller replaced by enableEdgeToEdge)
    implementation("com.google.accompanist:accompanist-permissions:0.37.3")

    implementation("androidx.room:room-runtime:2.8.5")
    ksp("androidx.room:room-compiler:2.8.5")
    implementation("com.google.ai.edge.litertlm:litertlm-android:0.20.1")
    implementation("com.openai:openai-java:5.0.1")
    implementation("com.github.jeziellago:compose-markdown:0.7.3")

    // Polar SDK + Rx
    implementation("com.github.polarofficial:polar-ble-sdk:8.6.0-java17")
    implementation("io.reactivex.rxjava3:rxjava:3.1.12")

    // Misc
    implementation("com.google.code.gson:gson:2.15.0")
    implementation("com.patrykandpatrick.vico:compose:3.4.0")
    implementation("com.kizitonwose.calendar:compose:2.10.1")
    implementation("androidx.health.connect:connect-client:1.1.0")
    implementation("com.github.kevinnzou:compose-progressindicator:1.0.0")

    // Tests
    testImplementation("org.robolectric:robolectric:4.18.1")
    testImplementation("io.github.takahirom.roborazzi:roborazzi:1.81.0")
    testImplementation("io.github.takahirom.roborazzi:roborazzi-compose:1.81.0")
    testImplementation("io.github.takahirom.roborazzi:roborazzi-compose-preview-scanner-support:1.81.0")
    testImplementation("io.github.sergio-sastre.ComposablePreviewScanner:android:0.11.1")
    @Suppress("AvoidDuplicateDependencies") // Required in a separate Gradle configuration.
    testImplementation("androidx.compose.ui:ui-test-junit4")
    @Suppress("AvoidDuplicateDependencies") // Required in a separate Gradle configuration.
    testImplementation("androidx.compose.ui:ui-tooling")
    testImplementation("junit:junit:4.13.2")
    // Real org.json for JVM unit tests (the android.jar stub only throws "not mocked").
    testImplementation("org.json:json:20260814")
    androidTestImplementation("androidx.test.ext:junit:1.3.0")
    androidTestImplementation("androidx.test.espresso:espresso-core:3.7.0")
    androidTestImplementation("androidx.test.uiautomator:uiautomator:2.4.1")
    coreLibraryDesugaring("com.android.tools:desugar_jdk_libs:2.1.5")
}





// StringResourcesParityTest reads res XML at runtime; res files are not task
// inputs, so without this Gradle skips the test when only resources change.
tasks.withType<Test>().configureEach {
    outputs.upToDateWhen { false }
}
