import * as React from "react";
import { cva, type VariantProps } from "class-variance-authority";
import { cn } from "@/lib/utils";

const badgeVariants = cva(
  "inline-flex items-center gap-1 rounded-full px-2.5 py-0.5 text-xs font-semibold transition-colors",
  {
    variants: {
      variant: {
        default: "bg-[#173D32]/10 text-[#173D32] border border-[#173D32]/20",
        success: "bg-[#39785B]/12 text-[#265A42] border border-[#39785B]/25",
        amber: "bg-[#D9A65A]/20 text-[#8A5A12] border border-[#D9A65A]/40",
        danger: "bg-[#DC2626]/10 text-[#991B1B] border border-[#DC2626]/25",
        neutral: "bg-[#ECEAE0] text-[#4E5752] border border-[#D8D4C5]",
      },
    },
    defaultVariants: {
      variant: "default",
    },
  }
);

export interface BadgeProps
  extends React.HTMLAttributes<HTMLSpanElement>,
    VariantProps<typeof badgeVariants> {}

export function Badge({ className, variant, ...props }: BadgeProps) {
  return (
    <span className={cn(badgeVariants({ variant }), className)} {...props} />
  );
}
