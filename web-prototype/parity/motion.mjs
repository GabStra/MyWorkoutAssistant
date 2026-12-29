// node parity/motion.mjs <movements dir> <java dump dir>
import { readFileSync, readdirSync } from 'node:fs';
import { Movement } from '../site/kotlin/web-prototype.mjs';

const [input, dumps] = process.argv.slice(2);
let worst = 0, values = 0, failed = 0;
for (const name of readdirSync(input).sort()) {
  const java = readFileSync(`${dumps}/${name.replace('.json', '.bin')}`);
  let at = 0;
  const movement = new Movement(readFileSync(`${input}/${name}`, 'utf8'), false);
  const compare = web => {
    const size = java.readInt32BE(at); at += 4;
    if (size !== web.length) throw new Error(`size ${web.length} in web, ${size} in Java`);
    for (let i = 0; i < size; i++, at += 4) worst = Math.max(worst, Math.abs(java.readFloatBE(at) - web[i]));
    values += size;
  };
  try {
    const n = movement.frameCount;
    for (const frame of [0, Math.floor(n / 2), n - 1]) {
      const body = movement.body(frame);
      compare(body.vertices); compare(body.colors);
    }
    compare(movement.camera(movement.yaw, movement.pitch, 1, false));
    compare(movement.floor(2, 800)?.vertices ?? []);
  } catch (error) { failed++; console.log(name, error.message.slice(0, 200)); }
}
console.log(`${readdirSync(input).length} movements, ${values} values, ${failed} failed, largest difference ${worst.toExponential(2)}`);
process.exitCode = failed || worst > 1e-3 ? 1 : 0;
