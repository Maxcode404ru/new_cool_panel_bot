"use client";

import { useCallback, useEffect, useRef, useState } from "react";

export type BroadcastMediaKind = "image" | "video";

interface BroadcastMediaUpload {
  uploading: boolean;
  error: string | null;
  previewUrl: string | null;
  previewKind: BroadcastMediaKind | null;
  upload: (file: File) => Promise<number | null>;
  reset: () => void;
}

export function useBroadcastMediaUpload(errorMessage: string): BroadcastMediaUpload {
  const [uploading, setUploading] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [previewUrl, setPreviewUrl] = useState<string | null>(null);
  const [previewKind, setPreviewKind] = useState<BroadcastMediaKind | null>(null);
  const previewRef = useRef<string | null>(null);

  const replacePreview = useCallback((url: string | null, kind: BroadcastMediaKind | null) => {
    if (previewRef.current) URL.revokeObjectURL(previewRef.current);
    previewRef.current = url;
    setPreviewUrl(url);
    setPreviewKind(kind);
  }, []);

  useEffect(() => () => {
    if (previewRef.current) URL.revokeObjectURL(previewRef.current);
  }, []);

  const upload = useCallback(
    async (file: File) => {
      setUploading(true);
      setError(null);
      replacePreview(URL.createObjectURL(file), file.type.startsWith("video/") ? "video" : "image");
      try {
        const form = new FormData();
        form.append("file", file);
        const res = await fetch("/api/cabinet/admin/broadcasts/media", { method: "POST", body: form });
        if (!res.ok) throw new Error("upload failed");
        const result: { media_asset_id: number } = await res.json();
        return result.media_asset_id;
      } catch {
        setError(errorMessage);
        replacePreview(null, null);
        return null;
      } finally {
        setUploading(false);
      }
    },
    [errorMessage, replacePreview]
  );

  const reset = useCallback(() => {
    setError(null);
    replacePreview(null, null);
  }, [replacePreview]);

  return { uploading, error, previewUrl, previewKind, upload, reset };
}
