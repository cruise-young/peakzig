import { describe, expect, it } from 'vitest';
import { hexToHslTriplet, normalizeHexColor } from '../themeAccent';

describe('themeAccent', () => {
  it('normalizes full and short hex values', () => {
    expect(normalizeHexColor('#E03481')).toBe('#e03481');
    expect(normalizeHexColor('e03481')).toBe('#e03481');
    expect(normalizeHexColor('#f3a')).toBe('#ff33aa');
  });

  it('rejects invalid color values', () => {
    expect(normalizeHexColor('pink')).toBeNull();
    expect(normalizeHexColor('#12')).toBeNull();
    expect(normalizeHexColor('#12345g')).toBeNull();
  });

  it('converts the default accent to an hsl triplet', () => {
    expect(hexToHslTriplet('#e03481')).toBe('333 74% 54%');
  });
});
