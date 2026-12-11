(function () {
  const TABLE_BODY_ID = 'modifiers-table-body';
  const MODIFIERS_JSON_PATH = 'modifiers.json';

  let allModifiers = [];
  let effectLinks, effectUrl;

  function modifierName(cell, name) {
    const block = name.match(/^(Chance to Block Debuff: )(.+?)( \(.+\))$/);
    const category = name.match(/^(.*?)(Physical Debuffed|Mental Debuffs)(.*)$/);
    const parts = block || category;
    if (!parts) {
      cell.textContent = name;
      return;
    }
    cell.append(parts[1]);
    parts[2].split(', ').forEach(function (term, index) {
      if (index) cell.append(', ');
      if (!effectLinks[term]) {
        cell.append(term);
        return;
      }
      const link = document.createElement('a');
      link.className = 'effect-reference-link';
      link.href = effectUrl + '#' + effectLinks[term];
      link.textContent = term;
      cell.append(link);
    });
    cell.append(parts[3]);
  }

  function buildRow(name, data) {
    const tr = document.createElement('tr');
    const validSlots = (data.validSlots || []).slice().sort(function (a, b) {
      return a.localeCompare(b, undefined, { sensitivity: 'base' });
    });
    const maxValue = data.maxValue != null && data.maxValue !== '' ? String(data.maxValue) : '—';
    modifierName(tr.insertCell(), name);
    tr.insertCell().textContent = maxValue;
    tr.insertCell().textContent = validSlots.join(', ') || '—';
    return tr;
  }

  function getSelectedSlotFilter() {
    const radio = document.querySelector('input[name="slotFilter"]:checked');
    return radio ? (radio.value || '') : '';
  }

  function getSearchQuery() {
    const input = document.getElementById('modifiers-search-input');
    return input ? (input.value || '').trim() : '';
  }

  function filterModifiers(modifiers, slot) {
    if (!slot) return modifiers;
    return modifiers.filter(function (entry) {
      const slots = entry.data.validSlots || [];
      return slots.indexOf(slot) !== -1;
    });
  }

  function filterBySearch(modifiers, query) {
    if (!query) return modifiers;
    const lower = query.toLowerCase();
    return modifiers.filter(function (entry) {
      return entry.name.toLowerCase().indexOf(lower) !== -1;
    });
  }

  function renderTable(modifiers) {
    const tbody = document.getElementById(TABLE_BODY_ID);
    if (!tbody) return;
    tbody.innerHTML = '';
    modifiers.forEach(function (entry) {
      tbody.appendChild(buildRow(entry.name, entry.data));
    });
  }

  function refreshTable() {
    const slot = getSelectedSlotFilter();
    const query = getSearchQuery();
    var filtered = filterModifiers(allModifiers, slot);
    filtered = filterBySearch(filtered, query);
    renderTable(filtered);
  }

  function init() {
    effectLinks = JSON.parse(document.getElementById('modifier-effect-links').textContent);
    effectUrl = document.querySelector('.modifiers-page').dataset.effectUrl;
    fetch(MODIFIERS_JSON_PATH)
      .then(function (res) {
        if (!res.ok) throw new Error('Failed to load modifiers.json');
        return res.json();
      })
      .then(function (json) {
        allModifiers = Object.keys(json)
          .map(function (name) {
            return { name: name, data: json[name] };
          })
          .sort(function (a, b) {
            return a.name.localeCompare(b.name, undefined, { sensitivity: 'base' });
          });
        refreshTable();
      })
      .catch(function (err) {
        console.error(err);
        var tbody = document.getElementById(TABLE_BODY_ID);
        if (tbody) {
          tbody.innerHTML =
            '<tr><td colspan="3">Could not load modifiers. Check the console.</td></tr>';
        }
      });

    document.querySelectorAll('input[name="slotFilter"]').forEach(function (radio) {
      radio.addEventListener('change', refreshTable);
    });

    var searchInput = document.getElementById('modifiers-search-input');
    if (searchInput) {
      searchInput.addEventListener('input', refreshTable);
    }
  }

  if (document.readyState === 'loading') {
    document.addEventListener('DOMContentLoaded', init);
  } else {
    init();
  }
})();
