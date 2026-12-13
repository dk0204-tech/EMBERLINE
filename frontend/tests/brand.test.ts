import { describe, expect, it } from 'vitest';
import { brand } from '@/lib/brand';
import { BALL_PRESET_META } from '@/lib/presets';
import { API_BASE_URL } from '@/lib/api';

describe('brand', () => {
  it('is centralized and non-empty', () => {
    expect(brand.name).toBe('Emberline');
    expect(brand.tagline.length).toBeGreaterThan(5);
  });
});

describe('preset metadata', () => {
  it('keeps the eight original presets with Ember as the brand default', () => {
    expect(BALL_PRESET_META.map((preset) => preset.name)).toEqual([
      'plasma',
      'aurora',
      'nebula',
      'ember',
      'frost',
      'solar',
      'eclipse',
      'abyss',
    ]);
    expect(BALL_PRESET_META.find((preset) => preset.name === 'ember')?.color).toBe('#FF8A2A');
  });
});

describe('api base url', () => {
  it('has no trailing slash', () => {
    expect(API_BASE_URL.endsWith('/')).toBe(false);
  });
});
