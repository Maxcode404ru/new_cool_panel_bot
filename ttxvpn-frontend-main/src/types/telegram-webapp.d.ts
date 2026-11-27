export {};

declare global {
  interface Window {
    Telegram?: {
      WebApp?: {
        initData: string;
        initDataUnsafe?: {
          user?: {
            id?: number | string;
          } | null;
        } | null;
        ready: () => void;
        openLink?: (url: string, options?: { try_instant_view?: boolean; try_browser?: string }) => void;
      };
    };
  }
}
