import {
  faClockRotateLeft,
  faDesktop,
  faFilm,
  faGauge,
  faGear,
  faTrashCan,
} from "@fortawesome/free-solid-svg-icons";
import type { IconDefinition } from "@fortawesome/free-solid-svg-icons";

export interface NavChild {
  label: string;
  to: string;
}

export interface NavItem {
  label: string;
  icon: IconDefinition;
  to?: string;
  prefix?: string;
  children?: NavChild[];
}

export const NAV: NavItem[] = [
  { label: "Dashboard", icon: faGauge, to: "/dashboard" },
  { label: "Candidates", icon: faTrashCan, to: "/candidates" },
  { label: "Library", icon: faFilm, to: "/library" },
  { label: "History", icon: faClockRotateLeft, to: "/history" },
  {
    label: "Settings",
    icon: faGear,
    prefix: "/settings",
    children: [
      { label: "Connect", to: "/settings/connect" },
      { label: "Subscriptions", to: "/settings/subscriptions" },
      { label: "Rules", to: "/settings/rules" },
      { label: "General", to: "/settings/general" },
    ],
  },
  {
    label: "System",
    icon: faDesktop,
    prefix: "/system",
    children: [
      { label: "Tasks", to: "/system/tasks" },
      { label: "Status", to: "/system/status" },
    ],
  },
];
