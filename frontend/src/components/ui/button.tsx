import * as React from "react";
import { cn } from "@/lib/utils";

export interface ButtonProps extends React.ButtonHTMLAttributes<HTMLButtonElement> {
  variant?: "primary" | "secondary" | "ghost" | "danger";
  size?: "sm" | "md" | "icon";
}

const variantClasses: Record<NonNullable<ButtonProps["variant"]>, string> = {
  primary:
    "bg-[var(--color-accent)] text-white hover:bg-[var(--color-accent-hover)] disabled:opacity-50",
  secondary:
    "bg-[var(--color-card)] text-[var(--color-text)] border border-[var(--color-border)] hover:border-[var(--color-border-strong)] hover:bg-[var(--color-subtle)] disabled:opacity-50",
  ghost:
    "text-[var(--color-text-secondary)] hover:bg-[var(--color-subtle)] hover:text-[var(--color-text)] disabled:opacity-50",
  danger:
    "bg-[#fff1f2] text-[#be123c] border border-[#fecdd3] hover:bg-[#ffe4e6] disabled:opacity-50",
};

const sizeClasses: Record<NonNullable<ButtonProps["size"]>, string> = {
  sm: "h-7 px-2.5 text-[13px] rounded-[6px]",
  md: "h-9 px-3.5 text-[14px] rounded-[8px]",
  icon: "h-8 w-8 rounded-[6px] p-0",
};

export const Button = React.forwardRef<HTMLButtonElement, ButtonProps>(
  ({ className, variant = "secondary", size = "md", type = "button", ...props }, ref) => (
    <button
      ref={ref}
      type={type}
      className={cn(
        "btn-press inline-flex items-center justify-center gap-1.5 font-medium whitespace-nowrap cursor-pointer disabled:cursor-not-allowed select-none",
        variantClasses[variant],
        sizeClasses[size],
        className,
      )}
      {...props}
    />
  ),
);
Button.displayName = "Button";
