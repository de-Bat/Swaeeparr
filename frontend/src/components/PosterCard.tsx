import type { ReactNode } from "react";
import styles from "./PosterCard.module.css";

interface Props {
  title: string;
  year: number | null;
  posterUrl: string | null;
  selected?: boolean;
  /** "poster" = vertical grid tile (desktop), "card" = horizontal list card (mobile). */
  variant?: "poster" | "card";
  onClick?: () => void;
  children?: ReactNode;
}

export default function PosterCard({
  title,
  year,
  posterUrl,
  selected = false,
  variant = "poster",
  onClick,
  children,
}: Props) {
  return (
    <div
      className={`${styles.card} ${variant === "card" ? styles.row : styles.tile} ${selected ? styles.selected : ""}`}
      onClick={onClick}
    >
      {posterUrl ? (
        <img className={styles.poster} src={posterUrl} alt={`${title} poster`} loading="lazy" />
      ) : (
        <div className={styles.poster} aria-hidden="true" />
      )}
      <div className={styles.body}>
        <div className={styles.heading}>
          <span className={styles.title}>{title}</span>
          {year != null && <span className={styles.year}>{year}</span>}
        </div>
        {children}
      </div>
    </div>
  );
}
