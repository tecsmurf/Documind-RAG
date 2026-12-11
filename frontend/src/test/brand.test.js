import { describe, expect, it } from 'vitest';
import { resolveBrand, splitName } from '../lib/brand-config';
import { ACCEPTED_FILE_TYPES } from '../lib/format';

describe('branding', () => {
  it('defaults to DocuMind with general copy', () => {
    const b = resolveBrand({});
    expect(b).toMatchObject({ mode: 'general', name: 'DocuMind', tagline: 'AI Document Intelligence' });
    expect(b.description).not.toMatch(/study/i);
  });

  it('uses study copy only when VITE_APP_MODE=study', () => {
    expect(resolveBrand({ VITE_APP_NAME: 'neurodocs' }).mode).toBe('general');
    const b = resolveBrand({ VITE_APP_NAME: 'neurodocs', VITE_APP_MODE: 'study' });
    expect(b).toMatchObject({ mode: 'study', name: 'neurodocs', tagline: 'AI study buddy' });
    expect(b.description).toMatch(/^neurodocs: an AI study buddy/);
  });

  it('lets each value be overridden', () => {
    const b = resolveBrand({ VITE_APP_NAME: ' Acme ', VITE_APP_TAGLINE: 'Docs Q&A', VITE_APP_DESCRIPTION: 'Custom.' });
    expect(b).toMatchObject({ name: 'Acme', tagline: 'Docs Q&A', description: 'Custom.' });
  });

  it('splits the logo name in two tones', () => {
    expect(splitName('DocuMind')).toEqual(['Docu', 'Mind']);
    expect(splitName('neurodocs')).toEqual(['neuro', 'docs']);
    expect(splitName('Acme')).toEqual(['Acme', '']);
  });
});

describe('upload inputs', () => {
  it('accept Word files and their MIME type', () => {
    expect(ACCEPTED_FILE_TYPES.split(',')).toEqual(expect.arrayContaining([
      '.pdf', '.docx', '.txt', '.md',
      'application/vnd.openxmlformats-officedocument.wordprocessingml.document',
    ]));
  });
});
