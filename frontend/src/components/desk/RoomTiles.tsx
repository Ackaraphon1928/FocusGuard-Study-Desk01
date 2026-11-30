import { Droplets, Sun, Thermometer, Volume2 } from 'lucide-react';
import type { DeskState } from '../../lib/types';
import { cameraIsTurning, readingText } from '../../lib/desk';
import { ReadingTile } from '../console';

/** Temperature, humidity, noise and the camera's light estimate. A missing value is "No reading", never 0. */
export function RoomTiles({ state }: { state: DeskState }) {
  const { sensors, settings } = state;
  const temperature = readingText(sensors.temperature_c, 1);
  const humidity = readingText(sensors.humidity_percent);
  const noise = readingText(sensors.noise_dbfs);
  const turning = cameraIsTurning(state);
  const lux = turning ? null : readingText(sensors.lux_estimate);
  const warm = sensors.temperature_c != null && sensors.temperature_c >= settings.warm_warning_c;
  const loud = sensors.noise_dbfs != null && sensors.noise_dbfs > settings.noise_warning_dbfs;
  return <div className="grid grid-cols-2 gap-3 md:grid-cols-4">
    <ReadingTile label="Temperature" icon={Thermometer} value={temperature} unit="°C" tone={warm ? 'warning' : 'default'} hint={warm ? `Warm. Your limit is ${settings.warm_warning_c} °C` : temperature === null ? 'The sensor hasn’t answered' : undefined} />
    <ReadingTile label="Humidity" icon={Droplets} value={humidity} unit="%" />
    <ReadingTile label="Noise" icon={Volume2} value={noise} unit="dBFS" tone={loud ? 'warning' : 'default'} hint={loud ? `Relative level · louder than your limit (${settings.noise_warning_dbfs})` : 'Relative level, not dB SPL'} />
    <ReadingTile label="Light" icon={Sun} value={lux === null ? null : `≈ ${lux}`} unit={lux === null ? undefined : 'lx'} hint={turning ? 'Hidden while the camera turns' : 'Estimate from the camera'} />
  </div>;
}
