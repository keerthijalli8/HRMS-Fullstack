import { publishLiveSync } from './liveSync.js';

/**
 * Use as the catch handler of a background save.
 * It tells the person that the change was not saved, then asks every open page to load the
 * server's version again, so the screen never keeps showing a change that does not exist.
 */
export function reportSaveError(what, reload) {
  return (error) => {
    const reason = error?.data?.message || error?.message || 'please try again.';
    window.dispatchEvent(new CustomEvent('hrms:toast', { detail: { type: 'error', message: `${what} was not saved: ${reason}` } }));
    if (reload) return reload();
    publishLiveSync(['all'], { reason: 'save-failed' });
    return undefined;
  };
}
