import { afterEach } from 'vitest';
import { cleanup } from '@testing-library/react';

// jsdom has no HTMLDialogElement.showModal/close; unit tests only need the
// open attribute and the close event the browser would fire.
if (typeof HTMLDialogElement !== 'undefined') {
  HTMLDialogElement.prototype.showModal ??= function (this: HTMLDialogElement) {
    this.setAttribute('open', '');
  };
  HTMLDialogElement.prototype.close ??= function (this: HTMLDialogElement) {
    this.removeAttribute('open');
    this.dispatchEvent(new Event('close'));
  };
}

afterEach(() => cleanup());

// Node's Request rejects the relative URLs the browser resolves against the page origin.
const NativeRequest = globalThis.Request;
globalThis.Request = class extends NativeRequest {
  constructor(input: RequestInfo | URL, init?: RequestInit) {
    super(typeof input === 'string' && input.startsWith('/') ? `http://127.0.0.1${input}` : input, init);
  }
};
