"""The page never has two buttons both labelled "Menu": the site's own bar button keeps the word (script in index.html), the
map's own button in the search card, which opens the layers, the hospital list and the sources, reads "Layers"."""
import re
from pathlib import Path

PAGE = Path(__file__).resolve().parent.parent / "page" / "index.html"


def menu_labels(html):
    """Every button label "Menu" in the page: a <button> whose text is Menu, or the site toggler's textContent = 'Menu'."""
    in_buttons = re.findall(r"<button\b[^>]*>\s*Menu\s*</button>", html)
    set_by_script = re.findall(r"\.textContent\s*=\s*'Menu'", html)
    return len(in_buttons) + len(set_by_script)


def test_the_search_cards_panel_button_reads_layers():
    html = PAGE.read_text(encoding="utf-8")
    m = re.search(r'<button\b[^>]*id="menu-btn"[^>]*>([^<]*)</button>', html)
    assert m and m.group(1).strip() == "Layers"


def test_only_the_site_bar_button_is_labelled_menu():
    assert menu_labels(PAGE.read_text(encoding="utf-8")) == 1


def test_negative_a_second_menu_label_is_counted():
    html = PAGE.read_text(encoding="utf-8").replace('aria-controls="menu-sheet">Layers</button>',
                                                    'aria-controls="menu-sheet">Menu</button>')
    assert menu_labels(html) == 2
