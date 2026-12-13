/**
 * Display metadata for the eight CrystalizedBall presets.
 * The authoritative values (strands, crackle, flares, glow, sparks, particles,
 * motion, depth, sway, twinkle, haze, dust speed) live in CrystalizedBall.tsx.
 */
export type BallPreset =
  | 'plasma'
  | 'aurora'
  | 'nebula'
  | 'ember'
  | 'frost'
  | 'solar'
  | 'eclipse'
  | 'abyss';

export const BALL_PRESET_META: { name: BallPreset; label: string; color: string }[] = [
  { name: 'plasma', label: 'Plasma', color: '#F25BD0' },
  { name: 'aurora', label: 'Aurora', color: '#5CFFC8' },
  { name: 'nebula', label: 'Nebula', color: '#9478FF' },
  { name: 'ember', label: 'Ember', color: '#FF8A2A' },
  { name: 'frost', label: 'Frost', color: '#BFE6FF' },
  { name: 'solar', label: 'Solar', color: '#FFD36E' },
  { name: 'eclipse', label: 'Eclipse', color: '#FFFFFF' },
  { name: 'abyss', label: 'Abyss', color: '#3F7BFF' },
];
