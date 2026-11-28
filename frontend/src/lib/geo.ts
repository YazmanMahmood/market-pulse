/**
 * Geography, for the one thing a map is better at than a list: showing that
 * everything happening is happening in one corner of the country.
 *
 * The coordinates are the real locations of the catalog's cities. The
 * outline is a deliberately coarse trace of Pakistan's border — enough to
 * orient a marker, not a survey, and labelled as such wherever it is drawn.
 * Nothing here is derived from business data, so plotting on it cannot
 * invent a figure; a city with no rows simply has no marker.
 */

export interface CityPoint {
  key: string;
  label: string;
  province: string;
  lat: number;
  lon: number;
}

/** Keyed by the catalog's city keys, so a `city_key` maps straight through. */
export const CITIES: CityPoint[] = [
  { key: "karachi", label: "Karachi", province: "sindh", lat: 24.86, lon: 67.01 },
  { key: "lahore", label: "Lahore", province: "punjab", lat: 31.55, lon: 74.34 },
  { key: "faisalabad", label: "Faisalabad", province: "punjab", lat: 31.42, lon: 73.08 },
  { key: "rawalpindi", label: "Rawalpindi", province: "punjab", lat: 33.6, lon: 73.04 },
  { key: "islamabad", label: "Islamabad", province: "ict", lat: 33.69, lon: 73.06 },
  { key: "multan", label: "Multan", province: "punjab", lat: 30.2, lon: 71.47 },
  { key: "gujranwala", label: "Gujranwala", province: "punjab", lat: 32.16, lon: 74.19 },
  { key: "sialkot", label: "Sialkot", province: "punjab", lat: 32.49, lon: 74.53 },
  { key: "sargodha", label: "Sargodha", province: "punjab", lat: 32.08, lon: 72.67 },
  { key: "bahawalpur", label: "Bahawalpur", province: "punjab", lat: 29.4, lon: 71.68 },
  { key: "peshawar", label: "Peshawar", province: "kp", lat: 34.01, lon: 71.58 },
  { key: "mardan", label: "Mardan", province: "kp", lat: 34.2, lon: 72.04 },
  { key: "abbottabad", label: "Abbottabad", province: "kp", lat: 34.15, lon: 73.22 },
  { key: "quetta", label: "Quetta", province: "balochistan", lat: 30.18, lon: 66.98 },
  { key: "gwadar", label: "Gwadar", province: "balochistan", lat: 25.13, lon: 62.33 },
  { key: "hyderabad", label: "Hyderabad", province: "sindh", lat: 25.4, lon: 68.37 },
  { key: "sukkur", label: "Sukkur", province: "sindh", lat: 27.7, lon: 68.86 },
  { key: "larkana", label: "Larkana", province: "sindh", lat: 27.56, lon: 68.21 },
  { key: "gilgit", label: "Gilgit", province: "gb", lat: 35.92, lon: 74.31 },
  { key: "muzaffarabad", label: "Muzaffarabad", province: "ajk", lat: 34.37, lon: 73.47 },
];

export const CITY_BY_KEY = new Map(CITIES.map((city) => [city.key, city]));

export const PROVINCE_LABELS: Record<string, string> = {
  punjab: "Punjab",
  sindh: "Sindh",
  kp: "Khyber Pakhtunkhwa",
  balochistan: "Balochistan",
  gb: "Gilgit-Baltistan",
  ajk: "Azad Jammu & Kashmir",
  ict: "Islamabad Capital Territory",
};

/**
 * A coarse national outline, as [lon, lat] pairs running clockwise from the
 * northern tip. Simplified to roughly forty vertices: it exists to place a
 * marker in a recognisable shape, and is always captioned as approximate.
 */
export const OUTLINE: [number, number][] = [
  [71.5, 36.9],
  [73.2, 36.85],
  [74.6, 37.05],
  [75.9, 36.7],
  [76.9, 35.5],
  [77.0, 34.9],
  [75.8, 34.5],
  [74.6, 34.1],
  [74.2, 33.2],
  [74.0, 32.5],
  [75.0, 32.4],
  [75.4, 31.1],
  [74.5, 30.4],
  [73.9, 29.9],
  [72.9, 28.0],
  [70.6, 27.7],
  [70.9, 26.5],
  [70.1, 25.4],
  [69.5, 24.3],
  [68.7, 23.75],
  [68.2, 24.25],
  [67.4, 24.0],
  [66.7, 24.8],
  [65.5, 25.1],
  [64.1, 25.3],
  [62.8, 25.0],
  [61.7, 25.1],
  [61.6, 26.2],
  [62.8, 27.2],
  [63.3, 29.0],
  [62.4, 29.5],
  [60.9, 29.85],
  [61.9, 31.4],
  [63.6, 31.0],
  [64.3, 31.6],
  [66.3, 31.0],
  [67.8, 31.4],
  [69.3, 31.8],
  [70.2, 33.4],
  [69.9, 34.1],
  [71.1, 34.4],
  [71.0, 35.3],
  [71.5, 36.9],
];

export const BOUNDS = { minLon: 60.5, maxLon: 77.5, minLat: 23.4, maxLat: 37.3 };

/**
 * Equirectangular, with the horizontal axis scaled by the cosine of the
 * mid-latitude. At Pakistan's latitudes a plain lon/lat plot stretches the
 * country about 25% too wide, which is enough to make Karachi and Lahore
 * look further apart than Karachi and Quetta.
 */
export function project(
  lon: number,
  lat: number,
  width: number,
  height: number,
): { x: number; y: number } {
  const midLat = ((BOUNDS.minLat + BOUNDS.maxLat) / 2) * (Math.PI / 180);
  const scaleX = Math.cos(midLat);

  const spanX = (BOUNDS.maxLon - BOUNDS.minLon) * scaleX;
  const spanY = BOUNDS.maxLat - BOUNDS.minLat;

  // Fit the whole span inside the box, centred, preserving aspect.
  const fit = Math.min(width / spanX, height / spanY);
  const offsetX = (width - spanX * fit) / 2;
  const offsetY = (height - spanY * fit) / 2;

  return {
    x: offsetX + (lon - BOUNDS.minLon) * scaleX * fit,
    y: offsetY + (BOUNDS.maxLat - lat) * fit,
  };
}
