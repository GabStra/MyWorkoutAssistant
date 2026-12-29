package parity

import com.gabstra.myworkoutassistant.motionrenderer.MovementScene
import java.io.DataOutputStream
import java.io.File

/** Writes the Java build's mesh for every movement in a folder, for comparison with the web build. */
fun main(args: Array<String>) {
    val (input, output) = args
    File(input).listFiles()!!.sorted().forEach { file ->
        val scene = MovementScene(file.readText(), false)
        DataOutputStream(File(output, file.nameWithoutExtension + ".bin").outputStream().buffered()).use { out ->
            fun write(values: FloatArray) { out.writeInt(values.size); values.forEach(out::writeFloat) }
            listOf(0, scene.frameCount / 2, scene.frameCount - 1).forEach { frame ->
                val body = scene.body(frame.toDouble())
                write(body.vertices)
                write(body.colors)
            }
            write(scene.camera(scene.yaw, scene.pitch, 1.0, false))
            write(scene.floor(2.0, 800)?.vertices ?: FloatArray(0))
        }
    }
}
