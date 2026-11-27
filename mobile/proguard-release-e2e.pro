# The separately minified test runner calls this class from the target app.
-keep class androidx.tracing.** { *; }
-keep class androidx.lifecycle.** { *; }
-keep class androidx.work.** { *; }
-keep class androidx.compose.** { *; }
-keep class androidx.** { *; }
-keep class com.google.android.gms.** { *; }
-keep class com.gabstra.myworkoutassistant.R$* { *; }
# The test runner links against the target's Kotlin runtime. Keep it while leaving UInt
# obfuscatable, since its release wire representation is the behavior under test.
-keep class !kotlin.UInt,kotlin.** { *; }
-keepclassmembers class kotlin.UInt { *** *(...); }
-keep class kotlinx.coroutines.** { *; }
# Instrumentation invokes these application classes from a separately optimized APK.
-keep class com.gabstra.myworkoutassistant.shared.** { *; }
-keep class com.gabstra.myworkoutassistant.sync.** { *; }
-keep class com.gabstra.myworkoutassistant.e2e.** { *; }
-keep class com.gabstra.myworkoutassistant.DataLayerSyncUtilsKt { *; }
-keep class com.gabstra.myworkoutassistant.ui.theme.** { *; }
-keep class com.gabstra.myworkoutassistant.workout.LoadingTextKt { *; }
-keep class com.gabstra.myworkoutassistant.composables.LoadingOverlayKt { *; }
