# Release instrumentation and the target app share these runtime libraries.
# R8 cannot see calls originating in the separately compiled test APK, so keep
# the shared test runtime only for release builds assembled by the E2E runner.
-keep class androidx.tracing.** { *; }
-keep class androidx.lifecycle.** { *; }
-keep class androidx.** { *; }
-keep class com.google.android.gms.** { *; }
-keep class com.gabstra.myworkoutassistant.R$* { *; }
-keep class kotlin.** { *; }
-keep class kotlinx.coroutines.** { *; }
-keep class com.gabstra.myworkoutassistant.e2e.** { *; }
-keep class com.gabstra.myworkoutassistant.sync.** { *; }
-keep class com.gabstra.myworkoutassistant.data.** { *; }
-keep class com.gabstra.myworkoutassistant.presentation.theme.** { *; }
-keep class com.gabstra.myworkoutassistant.composables.FullScreenLoadingIndicatorKt { *; }
-keep class com.gabstra.myworkoutassistant.composables.LoadingTextKt { *; }
-keep class com.gabstra.myworkoutassistant.shared.** { *; }
