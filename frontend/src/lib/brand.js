import { resolveBrand, splitName } from './brand-config';

const brand = resolveBrand(import.meta.env);

export const APP_NAME = brand.name;
export const APP_TAGLINE = brand.tagline;
export const APP_DESCRIPTION = brand.description;
export const IS_STUDY = brand.mode === 'study';
export { splitName };

const GENERAL = {
  authTagline: 'Ask your documents anything. Every answer cites its source.',
  dropTitle: 'Drop a document here',
  dropTitleCompact: 'Add a document',
  dropFormats: 'PDF · Word · TXT · MD',
  heroTitle: 'Bring your documents to life',
  heroBody: `Upload a PDF, Word, text or Markdown file. ${APP_NAME} reads it, splits it into passages and indexes them for cited answers.`,
  welcomeBody: 'Answers come only from your files, with numbered citations you can open.',
  askPlaceholder: 'Ask a question about your documents…',
  composerNote: `${APP_NAME} answers from your documents only. Check citations for important decisions.`,
  suggestions: ['Summarize the key points of my documents', 'What are the main conclusions?', 'List the important dates and numbers'],
};

const STUDY = {
  authTagline: 'Ask your notes anything. Every answer cites its page or section.',
  dropTitle: 'Drop your study notes here',
  dropTitleCompact: 'Add notes',
  dropFormats: 'PDF · Word (.docx)',
  heroTitle: 'Your study buddy for your own notes',
  heroBody: 'Upload lecture notes, handouts or chapters as PDF or Word files. Ask anything and get a short answer with the exact page or section it came from.',
  welcomeBody: `Short answers from your files only, each with its page or section. If it isn't in your notes, ${APP_NAME} will say so.`,
  askPlaceholder: 'Ask a question about your notes…',
  composerNote: `${APP_NAME} answers only from your uploaded materials and cites the page or section for every answer.`,
  suggestions: ['What are the key definitions in my notes?', 'Explain the main process in my notes step by step', 'What are the most important facts to revise?'],
};

/** UI copy for the current mode. Study wording only appears when VITE_APP_MODE=study. */
export const COPY = IS_STUDY ? STUDY : GENERAL;
