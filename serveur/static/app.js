// Petits comportements communs (aucune dépendance).
document.addEventListener("DOMContentLoaded", () => {
  // case « tout cocher »
  document.querySelectorAll("[data-tout]").forEach((maitre) => {
    maitre.addEventListener("change", () => {
      document.querySelectorAll(`input[name="${maitre.dataset.tout}"]`).forEach((c) => {
        if (!c.closest("tr") || c.closest("tr").style.display !== "none") c.checked = maitre.checked;
      });
      compter(maitre.dataset.tout);
    });
  });
  document.querySelectorAll("input[type=checkbox][name]").forEach((c) => c.addEventListener("change", () => compter(c.name)));

  // filtre instantané d'un tableau
  document.querySelectorAll("[data-filtre]").forEach((champ) => {
    const lignes = document.querySelectorAll(`#${champ.dataset.filtre} tbody tr`);
    champ.addEventListener("input", () => {
      const q = champ.value.trim().toLowerCase();
      let n = 0;
      lignes.forEach((tr) => {
        const ok = !q || tr.textContent.toLowerCase().includes(q);
        tr.style.display = ok ? "" : "none";
        if (ok) n++;
      });
      const cpt = document.querySelector(`[data-compte="${champ.dataset.filtre}"]`);
      if (cpt) cpt.textContent = n;
    });
  });

  // confirmation des actions importantes
  document.querySelectorAll("form[data-confirmer]").forEach((f) => {
    f.addEventListener("submit", (e) => {
      if (!window.confirm(f.dataset.confirmer)) e.preventDefault();
    });
  });

  // détail d'une anomalie dans le panneau de droite
  const panneau = document.getElementById("panneau");
  document.querySelectorAll("tr[data-detail]").forEach((tr) => {
    tr.addEventListener("click", async (e) => {
      if (e.target.closest("input, a, button, label")) return;
      document.querySelectorAll("tr.choisi").forEach((x) => x.classList.remove("choisi"));
      tr.classList.add("choisi");
      if (!panneau) return;
      panneau.innerHTML = "<p class='muet'>Chargement…</p>";
      const r = await fetch(tr.dataset.detail, { credentials: "same-origin" });
      panneau.innerHTML = await r.text();
      if (window.innerWidth < 900) panneau.scrollIntoView({ behavior: "smooth" });
    });
  });
  document.querySelectorAll("[data-selection]").forEach((e) => compter(e.dataset.selection));
  const premier = document.querySelector("tr[data-detail]");
  if (premier && panneau) premier.click();
});

function compter(nom) {
  const cpt = document.querySelector(`[data-selection="${nom}"]`);
  if (cpt) cpt.textContent = document.querySelectorAll(`input[name="${nom}"]:checked`).length;
}
