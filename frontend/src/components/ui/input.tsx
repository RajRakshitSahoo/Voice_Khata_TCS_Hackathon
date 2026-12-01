import * as React from "react";
import { cn } from "@/lib/utils";

export const Input = React.forwardRef<
  HTMLInputElement,
  React.InputHTMLAttributes<HTMLInputElement>
>(({ className, type, ...props }, ref) => (
  <input
    type={type}
    className={cn(
      "flex h-9 w-full rounded-lg border border-[#D5D1C3] bg-white px-3 py-1.5 text-sm text-[#282E2B] placeholder:text-[#7A847E] focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-[#39785B] focus-visible:border-[#39785B] disabled:cursor-not-allowed disabled:opacity-50",
      className
    )}
    ref={ref}
    {...props}
  />
));
Input.displayName = "Input";
