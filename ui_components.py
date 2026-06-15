from __future__ import annotations

from datetime import datetime
from html import escape
from pathlib import Path

import streamlit as st


STATUS_CLASSES = {
    "Pendiente": "status-pending",
    "En proceso": "status-progress",
    "Parcial": "status-partial",
    "Completada": "status-complete",
    "Rechazada": "status-rejected",
}


def load_css(path: str | Path) -> None:
    css = Path(path).read_text(encoding="utf-8")
    st.markdown(f"<style>{css}</style>", unsafe_allow_html=True)


def sidebar_brand() -> None:
    st.markdown(
        """
        <div class="brand">
          <div class="brand-mark">SF</div>
          <div class="brand-copy">
            <strong>Vyuda System</strong>
            <span>Restaurant Operations</span>
          </div>
        </div>
        """,
        unsafe_allow_html=True,
    )


def sidebar_profile(name: str, role: str) -> None:
    initials = "".join(part[:1] for part in name.split()[:2]).upper() or "US"
    st.markdown(
        f"""
        <div class="sidebar-profile">
          <div class="profile-row">
            <div class="avatar">{escape(initials)}</div>
            <div class="profile-copy">
              <strong>{escape(name)}</strong>
              <span>{escape(role)}</span>
            </div>
          </div>
        </div>
        """,
        unsafe_allow_html=True,
    )


def page_header(title: str, subtitle: str, eyebrow: str = "Operaciones") -> None:
    context = datetime.now().strftime("%d %b %Y · %H:%M")
    st.markdown(
        f"""
        <div class="topbar">
          <div>
            <div class="eyebrow">{escape(eyebrow)}</div>
            <h1>{escape(title)}</h1>
            <p>{escape(subtitle)}</p>
          </div>
          <div class="context-pill">Restaurante principal · {context}</div>
        </div>
        """,
        unsafe_allow_html=True,
    )


def metric_card(label: str, value, foot: str, color: str = "#155eef", soft: str = "#eff4ff") -> None:
    st.markdown(
        f"""
        <div class="metric-card" style="--metric-color:{color};--metric-soft:{soft}">
          <div class="metric-top">
            <span class="metric-label">{escape(label)}</span>
            <span class="metric-dot"></span>
          </div>
          <div class="metric-value">{escape(str(value))}</div>
          <div class="metric-foot">{escape(foot)}</div>
        </div>
        """,
        unsafe_allow_html=True,
    )


def section_heading(title: str, subtitle: str = "", badge: str = "") -> None:
    badge_html = f'<span class="status-badge status-progress">{escape(badge)}</span>' if badge else ""
    st.markdown(
        f"""
        <div class="section-heading">
          <div><h3>{escape(title)}</h3><p>{escape(subtitle)}</p></div>
          {badge_html}
        </div>
        """,
        unsafe_allow_html=True,
    )


def empty_state(title: str, description: str) -> None:
    st.markdown(
        f'<div class="empty-state"><strong>{escape(title)}</strong><span>{escape(description)}</span></div>',
        unsafe_allow_html=True,
    )


def status_badge(status: str) -> str:
    css_class = STATUS_CLASSES.get(status, "status-progress")
    return f'<span class="status-badge {css_class}">{escape(status)}</span>'


def queue_card(row) -> None:
    colors = {"Urgente": "#d92d20", "Evento": "#f79009", "Reposición": "#7f56d9", "Normal": "#98a2b3"}
    priority = str(row["PRIORIDAD"])
    st.markdown(
        f"""
        <div class="queue-card" style="--priority-color:{colors.get(priority, '#98a2b3')}">
          <div class="queue-card-top">
            <strong>{escape(str(row["ID"]))}</strong>
            {status_badge(str(row["ESTADO"]))}
          </div>
          <div class="queue-card-meta">
            {escape(str(row["ESTACION"]))} · {escape(str(row["SOLICITANTE"]))} ·
            {int(row["PRODUCTOS"])} productos · prioridad {escape(priority.lower())}
          </div>
        </div>
        """,
        unsafe_allow_html=True,
    )


def stock_row(row) -> None:
    st.markdown(
        f"""
        <div class="stock-row">
          <div>
            <div class="stock-name">{escape(str(row["PRODUCTO"]))}</div>
            <div class="stock-meta">{escape(str(row["ALMACEN"]))} · mínimo {row["STOCK_MINIMO"]:g}</div>
          </div>
          <div class="stock-qty">{row["STOCK"]:g} {escape(str(row["UNIDAD"]))}</div>
        </div>
        """,
        unsafe_allow_html=True,
    )


def detail_strip(items: list[tuple[str, str]]) -> None:
    content = "".join(
        f'<div class="detail-item"><span>{escape(label)}</span><strong>{escape(value)}</strong></div>'
        for label, value in items
    )
    st.markdown(f'<div class="detail-strip">{content}</div>', unsafe_allow_html=True)
