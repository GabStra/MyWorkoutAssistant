// Renderer, lights and floor. Light colours follow the legacy review scene.
import * as THREE from "three";

export function createScene(canvas, floorY) {
  const renderer = new THREE.WebGLRenderer({ canvas, antialias: true, preserveDrawingBuffer: true });
  renderer.setPixelRatio(1);
  const scene = new THREE.Scene();
  scene.background = new THREE.Color(0x05090c);
  scene.add(new THREE.AmbientLight(0x29404b, 0.5));
  scene.add(new THREE.HemisphereLight(0x9ff7ff, 0x03070a, 0.95));
  const key = new THREE.DirectionalLight(0xeaffff, 1.8);
  key.position.set(2, 4, 3);
  const rim = new THREE.DirectionalLight(0x2df0ff, 1.35);
  rim.position.set(-3, 2, -2);
  scene.add(key, rim);
  const grid = new THREE.GridHelper(4, 16, 0x1b6a78, 0x0f2f38);
  grid.position.y = floorY;
  scene.add(grid);
  return { renderer, scene, grid };
}
