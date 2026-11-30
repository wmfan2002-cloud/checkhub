import * as React from "react"
import { Slot } from "@radix-ui/react-slot"
import { cva, type VariantProps } from "class-variance-authority"

import { cn } from "@/shared/lib/cn"

const buttonVariants = cva(
  "inline-flex items-center justify-center gap-2 whitespace-nowrap rounded-full font-medium tracking-[-0.018em] transition-all duration-200 active:scale-[0.98] focus-visible:outline-2 focus-visible:outline-offset-[3px] focus-visible:outline-ring disabled:pointer-events-none disabled:opacity-40 [&_svg]:pointer-events-none [&_svg]:size-4 [&_svg]:shrink-0",
  {
    variants: {
      variant: {
        default:
          "bg-gradient-to-b from-[#3b82f6] to-[#2563eb] text-white shadow-[inset_0_1px_0_rgba(255,255,255,0.3),0_8px_24px_-6px_rgba(37,99,235,0.55)] hover:brightness-110 hover:shadow-[inset_0_1px_0_rgba(255,255,255,0.38),0_12px_28px_-6px_rgba(59,130,246,0.68)]",
        destructive:
          "bg-destructive text-white shadow-[inset_0_1px_0_rgba(255,255,255,0.22)] hover:opacity-90",
        outline:
          "border border-border bg-card/60 text-foreground backdrop-blur-sm hover:bg-secondary/80 hover:border-foreground/20",
        secondary:
          "border border-border/80 border-t-white/80 bg-secondary text-secondary-foreground hover:bg-accent dark:border-white/10 dark:border-t-white/20 dark:bg-[#20222b] dark:hover:bg-[#2a2d3a]",
        ghost: "text-foreground/85 hover:bg-secondary/75 hover:text-foreground",
        link: "text-link underline-offset-4 hover:underline px-0 h-auto",
      },
      size: {
        default: "h-9 px-4 text-[13px]",
        sm: "h-8 px-3.5 text-xs",
        lg: "h-11 px-[21px] text-[15px]",
        icon: "h-9 w-9 text-xs",
      },
    },
    defaultVariants: {
      variant: "default",
      size: "default",
    },
  }
)

export interface ButtonProps
  extends React.ButtonHTMLAttributes<HTMLButtonElement>,
    VariantProps<typeof buttonVariants> {
  asChild?: boolean
}

const Button = React.forwardRef<HTMLButtonElement, ButtonProps>(
  ({ className, variant, size, asChild = false, ...props }, ref) => {
    const Comp = asChild ? Slot : "button"
    return (
      <Comp
        className={cn(buttonVariants({ variant, size, className }))}
        ref={ref}
        {...props}
      />
    )
  }
)
Button.displayName = "Button"

export { Button, buttonVariants }
