document.addEventListener('DOMContentLoaded', () => {
  enable_expandable_div_buttons();
  enable_default_tabs();
  enable_tablinks();
  enable_navigation();
});

function enable_expandable_div_buttons() {
  var coll = document.getElementsByClassName("expandable-div");
  var i;

  for (i = 0; i < coll.length; i++) {
    coll[i].addEventListener("click", function () {
      this.classList.toggle("active-expanded-div");
      var content = this.nextElementSibling;
      if (content.style.display === "block") {
        content.style.display = "none";
      } else {
        content.style.display = "block";
      }
    });
  }
}

function enable_default_tabs() {
  if (location.pathname.includes('beginners-and-faq')) {
    initial_show_tab("Beginners")
  }
  else if (location.pathname.includes('profession')) {
    initial_show_tab("Prof1")
  }
}

function show_tab(evt, tab_name) {
  // Declare all variables
  var i, tabcontent, tablinks;

  // Get all elements with class="tabcontent" and hide them
  tabcontent = document.getElementsByClassName("tabcontent");
  for (i = 0; i < tabcontent.length; i++) {
    tabcontent[i].style.display = "none";
  }

  // Get all elements with class="tablinks" and remove the class "active"
  tablinks = document.getElementsByClassName("tablinks");
  for (i = 0; i < tablinks.length; i++) {
    tablinks[i].className = tablinks[i].className.replace(" active", "");
  }

  // Show the current tab, and add an "active" class to the button that opened the tab
  document.getElementById(tab_name).style.display = "block";
  evt.currentTarget.className += " active";
}

function initial_show_tab(tab_name) {
  // Declare all variables
  var i, tabcontent;

  // Get all elements with class="tabcontent" and hide them
  tabcontent = document.getElementsByClassName("tabcontent");
  for (i = 0; i < tabcontent.length; i++) {
    tabcontent[i].style.display = "none";
  }

  // Show the current tab
  document.getElementById(tab_name).style.display = "block";
}

function enable_tablinks() {
  var tablinks = document.getElementsByClassName("tablinks");
  for (var i = 0; i < tablinks.length; i++) {
    tablinks[i].classList.add("enabled");
  }
}

function enable_navigation() {
  const nav = document.getElementById('site-navigation');
  const toggle = document.querySelector('.nav-toggle');
  const mobileLayout = window.matchMedia('(max-width: 768px)');

  if (!nav || !toggle) return;

  const setOpen = (open) => {
    nav.classList.toggle('is-open', open);
    toggle.setAttribute('aria-expanded', String(open));
    toggle.querySelector('.nav-toggle__icon').textContent = open ? '✕' : '☰';
    toggle.querySelector('.nav-toggle__label').textContent = open ? 'Close' : 'Menu';
    nav.inert = mobileLayout.matches && !open;
  };

  toggle.addEventListener('click', () => setOpen(toggle.getAttribute('aria-expanded') !== 'true'));
  nav.addEventListener('click', (event) => {
    if (mobileLayout.matches && event.target.closest('a')) setOpen(false);
  });
  document.addEventListener('keydown', (event) => {
    if (event.key === 'Escape' && toggle.getAttribute('aria-expanded') === 'true') {
      setOpen(false);
      toggle.focus();
    }
  });
  mobileLayout.addEventListener('change', () => setOpen(false));
  setOpen(false);
}
