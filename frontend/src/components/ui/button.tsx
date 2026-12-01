import * as React from "react";
import { Slot } from "@radix-ui/react-slot";
import { cva, type VariantProps } from "class-variance-authority";
import { cn } from "@/lib/utils";

const buttonVariants = cva(
  "inline-flex items-center justify-center gap-2 whitespace-nowrap rounded-lg text-sm font-medium transition-colors focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-[#39785B] focus-visible:ring-offset-2 disabled:pointer-events-none disabled:opacity-50 cursor-pointer",
  {
    variants: {
      variant: {
        default: "bg-[#173D32] text-white hover:bg-[#1E4D3F] shadow-xs",
        secondary:
          "bg-[#ECEAE0] text-[#282E2B] hover:bg-[#E2DFD2] border border-[#D8D4C5]",
        accent:
          "bg-[#D9A65A] text-[#1D2420] hover:bg-[#CE9848] font-semibold shadow-xs",
        outline:
          "border border-[#D5D1C3] bg-white text-[#282E2B] hover:bg-[#F6F5EF]",
        ghost: "text-[#282E2B] hover:bg-[#ECEAE0]",
        destructive: "bg-[#B91C1C] text-white hover:bg-[#991B1B]",
      },
      size: {
        default: "h-10 px-4 py-2",
        sm: "h-8 rounded-md px-3 text-xs",
        lg: "h-11 rounded-lg px-6 text-sm",
        icon: "h-9 w-9",
      },
    },
    defaultVariants: {
      variant: "default",
      size: "default",
    },
  }
);

export interface ButtonProps
  extends React.ButtonHTMLAttributes<HTMLButtonElement>,
    VariantProps<typeof buttonVariants> {
  asChild?: boolean;
}

export const Button = React.forwardRef<HTMLButtonElement, ButtonProps>(
  ({ className, variant, size, asChild = false, ...props }, ref) => {
    const Comp = asChild ? Slot : "button";
    return (
      <Comp
        className={cn(buttonVariants({ variant, size, className }))}
        ref={ref}
        {...props}
      />
    );
  }
);
Button.displayName = "Button";
