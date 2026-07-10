export const THEME_ACCENT_STORAGE_KEY = 'plutus.themeAccentColor.v1';
export const DEFAULT_THEME_ACCENT_COLOR = '#e03481';

export function normalizeHexColor(value: string): string | null {
  const trimmed = value.trim().toLowerCase();
  const shortHexMatch = /^#?([0-9a-f]{3})$/.exec(trimmed);
  if (shortHexMatch) {
    const [r, g, b] = shortHexMatch[1].split('');
    return `#${r}${r}${g}${g}${b}${b}`;
  }

  const fullHexMatch = /^#?([0-9a-f]{6})$/.exec(trimmed);
  if (fullHexMatch) {
    return `#${fullHexMatch[1]}`;
  }

  return null;
}

export function hexToHslTriplet(hexColor: string): string {
  const normalized = normalizeHexColor(hexColor) || DEFAULT_THEME_ACCENT_COLOR;
  const red = parseInt(normalized.slice(1, 3), 16) / 255;
  const green = parseInt(normalized.slice(3, 5), 16) / 255;
  const blue = parseInt(normalized.slice(5, 7), 16) / 255;

  const max = Math.max(red, green, blue);
  const min = Math.min(red, green, blue);
  const lightness = (max + min) / 2;
  const delta = max - min;

  let hue = 0;
  let saturation = 0;

  if (delta !== 0) {
    saturation = delta / (1 - Math.abs(2 * lightness - 1));
    if (max === red) {
      hue = 60 * (((green - blue) / delta) % 6);
    } else if (max === green) {
      hue = 60 * ((blue - red) / delta + 2);
    } else {
      hue = 60 * ((red - green) / delta + 4);
    }
  }

  const normalizedHue = Math.round(hue < 0 ? hue + 360 : hue);
  const normalizedSaturation = Math.round(saturation * 100);
  const normalizedLightness = Math.round(lightness * 100);

  return `${normalizedHue} ${normalizedSaturation}% ${normalizedLightness}%`;
}

export function getStoredThemeAccentColor(): string {
  if (typeof window === 'undefined') {
    return DEFAULT_THEME_ACCENT_COLOR;
  }

  try {
    return normalizeHexColor(window.localStorage.getItem(THEME_ACCENT_STORAGE_KEY) || '')
      || DEFAULT_THEME_ACCENT_COLOR;
  } catch {
    return DEFAULT_THEME_ACCENT_COLOR;
  }
}

export function applyThemeAccentColor(color: string): string {
  const normalized = normalizeHexColor(color) || DEFAULT_THEME_ACCENT_COLOR;
  if (typeof document !== 'undefined') {
    document.documentElement.style.setProperty('--theme-primary', hexToHslTriplet(normalized));
  }
  return normalized;
}

export function persistThemeAccentColor(color: string): string {
  const normalized = applyThemeAccentColor(color);
  if (typeof window !== 'undefined') {
    try {
      window.localStorage.setItem(THEME_ACCENT_STORAGE_KEY, normalized);
    } catch {
      // Keep the in-memory CSS value even when browser storage is unavailable.
    }
  }
  return normalized;
}

export function resetThemeAccentColor(): string {
  if (typeof window !== 'undefined') {
    try {
      window.localStorage.removeItem(THEME_ACCENT_STORAGE_KEY);
    } catch {
      // Ignore storage failures and still restore the active CSS variable.
    }
  }
  return applyThemeAccentColor(DEFAULT_THEME_ACCENT_COLOR);
}
