// Bluetooth sensors. The connection lives here, so it survives moving between screens.
import { cyclingWattsJs } from './kotlin/web-prototype.mjs';

export const live = { heart: null, power: null };
const devices = {};

const kinds = {
  heart: ['heart_rate', 'heart_rate_measurement',
    data => data.getUint8(0) & 1 ? data.getUint16(1, true) : data.getUint8(1)],
  power: ['cycling_power', 'cycling_power_measurement',
    data => { const watts = cyclingWattsJs([...new Uint8Array(data.buffer, data.byteOffset, data.byteLength)]); return watts < 0 ? null : watts; }],
};

export const canConnect = !!navigator.bluetooth;
export const connected = kind => !!devices[kind]?.gatt.connected;

export async function connect(kind) {
  const [service, characteristic, parse] = kinds[kind];
  const device = await navigator.bluetooth.requestDevice({ filters: [{ services: [service] }] });
  device.addEventListener('gattserverdisconnected', () => { live[kind] = null; });
  const server = await device.gatt.connect();
  const value = await (await server.getPrimaryService(service)).getCharacteristic(characteristic);
  value.addEventListener('characteristicvaluechanged', event => {
    let reading = null;
    try { reading = parse(event.target.value); } catch { /* malformed packet */ }
    if (reading !== null) live[kind] = { value: reading, at: Date.now() };
  });
  await value.startNotifications();
  devices[kind] = device;
}

// A reading older than this is not shown as current.
export const current = kind => live[kind] && Date.now() - live[kind].at < 5000 ? live[kind].value : null;
