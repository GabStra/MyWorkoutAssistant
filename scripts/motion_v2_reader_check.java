// Feeds motion JSON to the app's compiled Kotlin reader. Run via scripts/motion_v2_reader_check.sh.
import java.io.*;
import java.nio.file.*;
import java.util.zip.*;
import com.google.gson.*;

public class motion_v2_reader_check {
    public static void main(String[] args) throws Exception {
        Class<?> renderer = Class.forName("com.gabstra.myworkoutassistant.motionrenderer.SkeletonMotionPreviewKt");
        var skeleton = renderer.getDeclaredMethod("parseWearSkeleton", String.class);
        skeleton.setAccessible(true);
        var bundle = renderer.getMethod("loadWearMovementBundle", String.class);
        int failures = 0;
        for (String arg : args) {
            try {
                String text = Files.readString(Path.of(arg));
                JsonObject root = JsonParser.parseString(text).getAsJsonObject();
                if (root.has("exerciseMovements")) { // plan written by generate-plan
                    for (JsonElement item : root.getAsJsonArray("exerciseMovements")) {
                        JsonObject backup = item.getAsJsonObject();
                        byte[] packed = java.util.Base64.getDecoder().decode(backup.get("compressedJsonBase64").getAsString());
                        String json = new String(new GZIPInputStream(new ByteArrayInputStream(packed)).readAllBytes(), "UTF-8");
                        check(json, backup.getAsJsonObject("movementRef").get("contentHash").getAsString());
                        if (json.contains("\"wear_movement_bundle_json_v2\"")) bundle.invoke(null, json);
                        else skeleton.invoke(null, json);
                    }
                    System.out.println("OK plan " + arg);
                } else if (root.has("segments")) {
                    bundle.invoke(null, text);
                    System.out.println("OK bundle " + arg);
                } else {
                    skeleton.invoke(null, text);
                    System.out.println("OK skeleton " + arg);
                }
            } catch (Throwable error) {
                Throwable cause = error;
                while (cause.getCause() != null) cause = cause.getCause();
                String where = java.util.Arrays.stream(cause.getStackTrace()).filter(f -> f.getClassName().startsWith("com.gabstra")).limit(3).map(String::valueOf).reduce("", (a, b) -> a + " at " + b);
                failures++;
                System.out.println("REJECTED " + arg + ": " + cause + where);
            }
        }
        System.exit(failures == 0 ? 0 : 1);
    }

    static void check(String json, String hash) throws Exception {
        var digest = java.security.MessageDigest.getInstance("SHA-256").digest(json.getBytes("UTF-8"));
        if (!java.util.HexFormat.of().formatHex(digest).equalsIgnoreCase(hash)) throw new IllegalStateException("contentHash mismatch");
    }
}
