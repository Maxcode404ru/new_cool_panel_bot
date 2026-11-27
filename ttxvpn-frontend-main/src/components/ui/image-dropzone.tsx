"use client";

import { useRef, useState } from "react";
import { Paperclip, UploadCloud } from "lucide-react";
import {
  addTicketImages,
  TICKET_IMAGE_TYPES,
  TICKET_MESSAGE_MAX_IMAGES,
  validateTicketImage,
  type TicketImageProblem,
} from "@/lib/support";

const ACCEPTED_TYPES = TICKET_IMAGE_TYPES.join(",");

interface ImageDropzoneCommonProps {
  onError: (problem: TicketImageProblem) => void;
  variant?: "full" | "compact";
  chooseLabel: string;
  removeLabel: string;
  dropLabel: string;
  hintLabel: string;
}

type ImageDropzoneProps = ImageDropzoneCommonProps & (
  | {
      multiple?: false;
      image: File | null;
      onChange: (file: File | null) => void;
      images?: never;
      onImagesChange?: never;
      onLimit?: never;
    }
  | {
      multiple: true;
      images: File[];
      onImagesChange: (files: File[]) => void;
      onLimit: () => void;
      image?: never;
      onChange?: never;
    }
);

export function ImageDropzone(props: ImageDropzoneProps) {
  const inputRef = useRef<HTMLInputElement>(null);
  const [dragOver, setDragOver] = useState(false);
  const multiple = props.multiple === true;
  const selectedImages = multiple ? props.images : props.image ? [props.image] : [];

  function handleFiles(files: FileList | null) {
    const selected = Array.from(files ?? []);
    if (selected.length === 0) return;

    if (!multiple) {
      const file = selected[0];
      const problem = validateTicketImage(file);
      if (problem) {
        props.onError(problem);
        return;
      }
      props.onChange(file);
      return;
    }

    const result = addTicketImages(props.images, selected);
    props.onImagesChange(result.images);
    if (result.problem === "limit") props.onLimit();
    else if (result.problem) props.onError(result.problem);
  }

  function removeImage(index: number) {
    if (multiple) props.onImagesChange(props.images.filter((_, imageIndex) => imageIndex !== index));
    else props.onChange(null);
  }

  const fileInput = (
    <input
      ref={inputRef}
      type="file"
      accept={ACCEPTED_TYPES}
      multiple={multiple}
      className="hidden"
      onChange={(e) => {
        handleFiles(e.target.files);
        e.currentTarget.value = "";
      }}
    />
  );

  if (props.variant === "compact") {
    return (
      <div className="flex flex-col gap-1.5">
        <div className="flex items-center gap-2">
          <label className="flex items-center gap-1.5 text-xs text-muted-foreground hover:text-foreground transition-colors cursor-pointer">
            <Paperclip size={14} />
            {multiple ? props.chooseLabel : selectedImages[0]?.name ?? props.chooseLabel}
            <input
              type="file"
              accept={ACCEPTED_TYPES}
              multiple={multiple}
              className="hidden"
              onChange={(e) => {
                handleFiles(e.target.files);
                e.currentTarget.value = "";
              }}
            />
          </label>
          {multiple && <span className="text-[11px] text-muted-foreground">{props.images.length}/{TICKET_MESSAGE_MAX_IMAGES}</span>}
          {!multiple && selectedImages[0] && (
            <button type="button" onClick={() => removeImage(0)} className="rounded-md border border-border px-2 py-1 text-[11px] text-muted-foreground transition-colors hover:text-foreground">
              {props.removeLabel}
            </button>
          )}
        </div>
        {multiple && props.images.map((image, index) => (
          <div key={`${image.name}-${image.size}-${index}`} className="flex min-w-0 items-center gap-2 text-[11px] text-muted-foreground">
            <span className="truncate">{image.name}</span>
            <button type="button" onClick={() => removeImage(index)} className="shrink-0 rounded-md border border-border px-2 py-1 transition-colors hover:text-foreground">
              {props.removeLabel}
            </button>
          </div>
        ))}
      </div>
    );
  }

  if (!multiple && selectedImages[0]) {
    return (
      <div
        onDragOver={(e) => {
          e.preventDefault();
          setDragOver(true);
        }}
        onDragLeave={() => setDragOver(false)}
        onDrop={(e) => {
          e.preventDefault();
          setDragOver(false);
          handleFiles(e.dataTransfer.files);
        }}
        className={`border border-dashed rounded-lg px-4 py-4 text-center transition-colors ${
          dragOver ? "border-accent-mid bg-accent/5" : "border-border"
        }`}
      >
        <div className="flex items-center justify-center gap-2 text-sm">
          <Paperclip size={14} className="text-muted-foreground shrink-0" />
          <span className="truncate max-w-[200px]">{selectedImages[0].name}</span>
          <button type="button" onClick={() => removeImage(0)} className="shrink-0 rounded-md border border-border px-2 py-1 text-[11px] text-muted-foreground transition-colors hover:text-accent-bright">
            {props.removeLabel}
          </button>
        </div>
        {fileInput}
      </div>
    );
  }

  return (
    <div
      onDragOver={(e) => {
        e.preventDefault();
        setDragOver(true);
      }}
      onDragLeave={() => setDragOver(false)}
      onDrop={(e) => {
        e.preventDefault();
        setDragOver(false);
        handleFiles(e.dataTransfer.files);
      }}
      className={`border border-dashed rounded-lg px-4 py-4 text-center transition-colors ${
        dragOver ? "border-accent-mid bg-accent/5" : "border-border"
      }`}
    >
      <div className="flex flex-col items-center gap-1.5 text-xs text-muted-foreground">
        {multiple ? (
          <>
            <UploadCloud size={20} className="text-muted-foreground" />
            <button type="button" onClick={() => inputRef.current?.click()} className="text-accent-bright hover:opacity-80 font-medium">
              {props.chooseLabel}
            </button>
            <span>{props.dropLabel}</span>
            <span className="text-[11px] opacity-70">{props.hintLabel}</span>
            <span className="text-[11px]">{props.images.length}/{TICKET_MESSAGE_MAX_IMAGES}</span>
          </>
        ) : (
          <>
            <UploadCloud size={20} className="text-muted-foreground" />
            <button type="button" onClick={() => inputRef.current?.click()} className="text-accent-bright hover:opacity-80 font-medium">
              {props.chooseLabel}
            </button>
            <span>{props.dropLabel}</span>
            <span className="text-[11px] opacity-70">{props.hintLabel}</span>
          </>
        )}
      </div>
      {multiple && props.images.length > 0 && (
        <div className="mt-3 space-y-1.5">
          {props.images.map((image, index) => (
            <div key={`${image.name}-${image.size}-${index}`} className="flex min-w-0 items-center justify-center gap-2 text-xs">
              <Paperclip size={14} className="text-muted-foreground shrink-0" />
              <span className="truncate max-w-[200px]">{image.name}</span>
              <button type="button" onClick={() => removeImage(index)} className="shrink-0 rounded-md border border-border px-2 py-1 text-[11px] text-muted-foreground transition-colors hover:text-accent-bright">
                {props.removeLabel}
              </button>
            </div>
          ))}
        </div>
      )}
      {fileInput}
    </div>
  );
}
