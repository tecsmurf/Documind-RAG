import { describe, expect, it } from 'vitest';
import { citationLabel, isNotFound, stripSourceLines } from '../lib/markdown';

describe('neurodocs citations', () => {
  it('uses the server label for pages and sections', () => {
    expect(citationLabel({ filename: 'Biology_Notes.pdf', page_number: 12, label: 'Biology_Notes.pdf, p. 12' })).toBe('Biology_Notes.pdf, p. 12');
    expect(citationLabel({ filename: 'Chapter3.docx', label: "Chapter3.docx, section 'Photosynthesis'" })).toBe(
      "Chapter3.docx, section 'Photosynthesis'",
    );
    expect(citationLabel({ filename: 'old.pdf', page_number: 3 })).toBe('old.pdf, p. 3');
  });

  it('hides trailing Source lines only when chips are shown', () => {
    const text = "Plants make glucose [1].\n\nSource: Chapter3.docx, section 'Photosynthesis'";
    expect(stripSourceLines(text, [{ index: 1 }])).toBe('Plants make glucose [1].');
    expect(stripSourceLines(text, [])).toBe(text);
  });

  it('recognises the grounded not-found reply', () => {
    expect(isNotFound("I couldn't find this in your uploaded materials.")).toBe(true);
    expect(isNotFound('I couldn’t find this in your uploaded materials. Upload a PDF.')).toBe(true);
    expect(isNotFound('Photosynthesis happens in chloroplasts [1].')).toBe(false);
  });
});
