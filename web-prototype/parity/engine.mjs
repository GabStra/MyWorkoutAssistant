// Compares today's sets built by Java and by the web build. Ids of generated sets are random, so ignored.
import { readFileSync } from 'node:fs';
const read = path => readFileSync(path, 'utf8').trim().split('\n').map(line => JSON.parse(line, (key, value) => key === 'id' ? undefined : value));
const [web, java] = process.argv.slice(2).map(read);
const failed = web.filter((w, i) => JSON.stringify(w) !== JSON.stringify(java[i])).length;
console.log(`${web.length} exercises, ${java.length} from Java, ${failed} differ`);
process.exit(failed || web.length !== java.length ? 1 : 0);
