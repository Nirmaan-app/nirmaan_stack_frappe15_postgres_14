/**
 * Role color mappings for Nirmaan Stack user management
 * Each role has a consistent color scheme used across badges, avatars, and UI elements
 */

export interface RoleColorScheme {
  bg: string;
  text: string;
  border: string;
  dot: string;
  gradient: string;
  ring: string;
}

export const ROLE_COLORS: Record<string, RoleColorScheme> = {
  "Nirmaan Admin Profile": {
    bg: "bg-red-50",
    text: "text-red-700",
    border: "border-red-200",
    dot: "bg-red-500",
    gradient: "bg-gradient-to-br from-red-500 to-rose-600",
    ring: "ring-red-500/30",
  },
  // ADR-0055: mirrors Admin's access, but keeps a badge of its own so the two stay tellable apart.
  "Nirmaan Software Developer Profile": {
    bg: "bg-orange-50",
    text: "text-orange-700",
    border: "border-orange-200",
    dot: "bg-orange-500",
    gradient: "bg-gradient-to-br from-orange-500 to-amber-600",
    ring: "ring-orange-500/30",
  },
  "Nirmaan Project Lead Profile": {
    bg: "bg-amber-50",
    text: "text-amber-700",
    border: "border-amber-200",
    dot: "bg-amber-500",
    gradient: "bg-gradient-to-br from-amber-500 to-orange-600",
    ring: "ring-amber-500/30",
  },
  "Nirmaan Project Manager Profile": {
    bg: "bg-blue-50",
    text: "text-blue-700",
    border: "border-blue-200",
    dot: "bg-blue-500",
    gradient: "bg-gradient-to-br from-blue-500 to-indigo-600",
    ring: "ring-blue-500/30",
  },
  "Nirmaan Procurement Executive Profile": {
    bg: "bg-emerald-50",
    text: "text-emerald-700",
    border: "border-emerald-200",
    dot: "bg-emerald-500",
    gradient: "bg-gradient-to-br from-emerald-500 to-teal-600",
    ring: "ring-emerald-500/30",
  },
  // Procurement Lead shares Procurement Executive's access but keeps its own
  // shade (teal, adjacent to Executive's emerald) so the two stay tellable apart
  // on badges and avatars.
  "Nirmaan Procurement Lead Profile": {
    bg: "bg-teal-50",
    text: "text-teal-700",
    border: "border-teal-200",
    dot: "bg-teal-500",
    gradient: "bg-gradient-to-br from-teal-500 to-cyan-600",
    ring: "ring-teal-500/30",
  },
  // The two sides of the split. Green keeps Material in the Executive/Lead
  // colour family (emerald, teal); Service moves away to violet because it is
  // the genuinely different job, not a variant of the material one.
  "Nirmaan Material Procurement Executive Profile": {
    bg: "bg-green-50",
    text: "text-green-700",
    border: "border-green-200",
    dot: "bg-green-500",
    gradient: "bg-gradient-to-br from-green-500 to-emerald-600",
    ring: "ring-green-500/30",
  },
  "Nirmaan Service Procurement Executive Profile": {
    bg: "bg-violet-50",
    text: "text-violet-700",
    border: "border-violet-200",
    dot: "bg-violet-500",
    gradient: "bg-gradient-to-br from-violet-500 to-purple-600",
    ring: "ring-violet-500/30",
  },
  "Nirmaan Accountant Profile": {
    bg: "bg-purple-50",
    text: "text-purple-700",
    border: "border-purple-200",
    dot: "bg-purple-500",
    gradient: "bg-gradient-to-br from-purple-500 to-violet-600",
    ring: "ring-purple-500/30",
  },
  "Nirmaan Accountant Lead Profile": {
    bg: "bg-fuchsia-50",
    text: "text-fuchsia-700",
    border: "border-fuchsia-200",
    dot: "bg-fuchsia-500",
    gradient: "bg-gradient-to-br from-fuchsia-500 to-pink-600",
    ring: "ring-fuchsia-500/30",
  },
  "Nirmaan Estimates Executive Profile": {
    bg: "bg-cyan-50",
    text: "text-cyan-700",
    border: "border-cyan-200",
    dot: "bg-cyan-500",
    gradient: "bg-gradient-to-br from-cyan-500 to-sky-600",
    ring: "ring-cyan-500/30",
  },
  "Nirmaan Billing Executive Profile": {
    bg: "bg-sky-50",
    text: "text-sky-700",
    border: "border-sky-200",
    dot: "bg-sky-500",
    gradient: "bg-gradient-to-br from-sky-500 to-blue-600",
    ring: "ring-sky-500/30",
  },
  "Nirmaan Design Executive Profile": {
    bg: "bg-pink-50",
    text: "text-pink-700",
    border: "border-pink-200",
    dot: "bg-pink-500",
    gradient: "bg-gradient-to-br from-pink-500 to-rose-600",
    ring: "ring-pink-500/30",
  },
  "Nirmaan Design Lead Profile": {
    bg: "bg-indigo-50",
    text: "text-indigo-700",
    border: "border-indigo-200",
    dot: "bg-indigo-500",
    gradient: "bg-gradient-to-br from-indigo-500 to-purple-600",
    ring: "ring-indigo-500/30",
  },
  "Nirmaan PMO Executive Profile": {
    bg: "bg-teal-50",
    text: "text-teal-700",
    border: "border-teal-200",
    dot: "bg-teal-500",
    gradient: "bg-gradient-to-br from-teal-500 to-cyan-600",
    ring: "ring-teal-500/30",
  },
  "Nirmaan HR Executive Profile": {
    bg: "bg-lime-50",
    text: "text-lime-700",
    border: "border-lime-200",
    dot: "bg-lime-500",
    gradient: "bg-gradient-to-br from-lime-500 to-green-600",
    ring: "ring-lime-500/30",
  },
  // Rose is the only hue no other role uses; the deeper 100/800 shade keeps it apart from Admin's light red.
  "Nirmaan HR Lead Profile": {
    bg: "bg-rose-100",
    text: "text-rose-800",
    border: "border-rose-300",
    dot: "bg-rose-600",
    gradient: "bg-gradient-to-br from-rose-500 to-rose-700",
    ring: "ring-rose-500/30",
  },
};

// Default fallback colors for unknown roles
const DEFAULT_COLORS: RoleColorScheme = {
  bg: "bg-gray-50",
  text: "text-gray-700",
  border: "border-gray-200",
  dot: "bg-gray-500",
  gradient: "bg-gradient-to-br from-gray-500 to-slate-600",
  ring: "ring-gray-500/30",
};

/**
 * Get color scheme for a role profile
 * @param roleProfile - The full role profile name (e.g., "Nirmaan Admin Profile")
 * @returns RoleColorScheme object with all color classes
 */
export function getRoleColors(roleProfile: string | undefined | null): RoleColorScheme {
  if (!roleProfile) return DEFAULT_COLORS;
  return ROLE_COLORS[roleProfile] || DEFAULT_COLORS;
}

/**
 * Get short display label for a role profile
 * @param roleProfile - The full role profile name
 * @returns Short label (e.g., "Admin", "Project Lead")
 */
export function getRoleLabel(roleProfile: string | undefined | null): string {
  if (!roleProfile) return "Unknown";
  return roleProfile
    .replace("Nirmaan ", "")
    .replace(" Profile", "");
}

/**
 * Role options for dropdowns and filters
 */
export const ROLE_OPTIONS: { label: string; value: string }[] = [
  { label: "Admin", value: "Nirmaan Admin Profile" },
  { label: "Software Developer", value: "Nirmaan Software Developer Profile" },
  { label: "PMO Executive", value: "Nirmaan PMO Executive Profile" },
  { label: "Project Lead", value: "Nirmaan Project Lead Profile" },
  { label: "Project Manager", value: "Nirmaan Project Manager Profile" },
  { label: "Procurement Executive", value: "Nirmaan Procurement Executive Profile" },
  { label: "Procurement Lead", value: "Nirmaan Procurement Lead Profile" },
  { label: "Material Procurement Executive", value: "Nirmaan Material Procurement Executive Profile" },
  { label: "Service Procurement Executive", value: "Nirmaan Service Procurement Executive Profile" },
  { label: "Accountant", value: "Nirmaan Accountant Profile" },
  { label: "Accountant Lead", value: "Nirmaan Accountant Lead Profile" },
  { label: "Estimates Executive", value: "Nirmaan Estimates Executive Profile" },
  { label: "Billing Executive", value: "Nirmaan Billing Executive Profile" },
  { label: "Design Executive", value: "Nirmaan Design Executive Profile" },
  { label: "Design Lead", value: "Nirmaan Design Lead Profile" },
  { label: "HR Executive", value: "Nirmaan HR Executive Profile" },
  { label: "HR Lead", value: "Nirmaan HR Lead Profile" },
];
