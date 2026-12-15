// Logo van iExist (bron: iexist.nl, iExist-logo-X-white.svg). De letters krijgen `color`
// (standaard de tekstkleur, zodat print:text-… werkt); het accent rechtsboven is altijd geel.

import { cn } from "@/lib/utils"

export function IExistLogo({ color = "currentColor", className }: { color?: string; className?: string }) {
  return (
    <svg
      role="img"
      aria-label="iExist"
      viewBox="0 0 1776 421.61"
      xmlns="http://www.w3.org/2000/svg"
      className={cn("block h-auto w-[120px]", className)}
    >
      <path fill="#FAB806" d="M1670.6,81.51h105.4V4.41h-301.5v77.1h102.4v70.2l93.7-70.2h0Z" />
      <g fill={color}>
        <path d="M502.9,343.51v77.3H185.3V4.41h310v77.3h-215.7v90.4h190.4v75h-190.4v96.4h223.3Z" />
        <path d="M1114.5,374.31l32.2-70.2c34.6,24.7,86.1,42,135.3,42,56.2,0,79.1-18.4,79.1-43.1,0-75.4-238.5-23.6-238.5-173.1,0-68.4,56.2-125.4,172.8-125.4,51.6,0,104.3,12.1,142.4,35.7l-29.3,70.8c-38.1-21.3-77.3-31.6-113.7-31.6-56.2,0-77.9,20.7-77.9,46,0,74.2,238.5,23,238.5,170.8,0,67.3-56.8,124.8-174,124.8-65-.2-130.6-19.1-166.9-46.7h0Z" />
        <rect x="984.3" y="104.81" width="93.7" height="316" />
        <rect x="984.3" y="4.41" width="93.7" height="77" />
        <rect y="104.81" width="93.7" height="316" />
        <rect y="4.41" width="93.7" height="77" />
        <polygon points="696.16 349.5 795.99 201.1 654.6 4.41 546.8 4.41 690.9 209.11 539.2 420.91 648.2 420.91 696.19 349.52 696.16 349.5" />
        <polygon points="1576.9 180.94 1576.9 421.61 1670.6 421.11 1670.6 110.82 1576.9 180.94" />
        <polygon points="810.56 221.36 759.62 297.07 844.4 420.91 954 420.91 810.56 221.36" />
        <polygon points="810.01 180.52 941.09 0 838.59 0 760.65 111.94 810.01 180.52" />
      </g>
    </svg>
  )
}
