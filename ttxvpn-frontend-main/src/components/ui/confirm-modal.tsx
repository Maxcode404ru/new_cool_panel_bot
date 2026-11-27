"use client";

import { Modal } from "@/components/ui/modal";
import { buttonVariants } from "@/components/ui/button-variants";

interface ConfirmModalProps {
  heading: string;
  description?: string;
  confirmLabel: string;
  cancelLabel: string;
  onConfirm: () => void;
  onCancel: () => void;
}

export function ConfirmModal({ heading, description, confirmLabel, cancelLabel, onConfirm, onCancel }: ConfirmModalProps) {
  return (
    <Modal onClose={onCancel} closeLabel={cancelLabel}>
      <h2 className={description ? "text-base font-semibold mb-2" : "text-base font-semibold mb-5"}>{heading}</h2>
      {description && <p className="text-sm text-muted-foreground leading-relaxed mb-5">{description}</p>}

      <div className="flex gap-2">
        <button
          type="button"
          onClick={onCancel}
          className={buttonVariants({ variant: "secondary", size: "md", className: "flex-1" })}
        >
          {cancelLabel}
        </button>
        <button
          type="button"
          onClick={onConfirm}
          className={buttonVariants({ variant: "primary", size: "md", className: "flex-1" })}
        >
          {confirmLabel}
        </button>
      </div>
    </Modal>
  );
}
