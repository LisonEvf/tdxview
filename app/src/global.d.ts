import type { AppApi } from './types';

declare global {
  interface Window {
    tdxview: AppApi;
  }
}

export {};
