package parity

import java.io.File

/** Runs the same exercise inputs as the web build. Usage: <inputs.jsonl> <outputs.jsonl> */
fun main(args: Array<String>) {
    File(args[1]).writeText(File(args[0]).readLines().joinToString("\n") { web.prepareExercise(it) })
}
