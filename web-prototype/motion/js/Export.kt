@file:OptIn(ExperimentalJsExport::class)

package com.gabstra.myworkoutassistant.motionrenderer

@JsExport
class Mesh(val vertices: FloatArray, val colors: FloatArray, val indices: IntArray)

@JsExport
class Movement(json: String, watch: Boolean) {
    private val scene = MovementScene(json, watch)
    val frameCount = scene.frameCount
    val fps = scene.fps
    val loop = scene.loop
    val yaw = scene.yaw
    val pitch = scene.pitch
    val keyLight = scene.keyLight
    private fun SceneMesh.export() = Mesh(vertices, colors, indices)
    fun body(cursor: Double): Mesh = scene.body(cursor).export()
    fun floor(projectionHeight: Double, viewportHeight: Int): Mesh? = scene.floor(projectionHeight, viewportHeight)?.export()
    fun camera(yaw: Float, pitch: Float, aspect: Double, round: Boolean): FloatArray = scene.camera(yaw, pitch, aspect, round)
}
