"""
Widget manager for field plot UI controls.
"""

import numpy as np
from matplotlib.patches import Rectangle
from matplotlib.widgets import RadioButtons, Slider, Button, CheckButtons, TextBox
from typing import Callable, List, Optional, Tuple


class WidgetManager:
    """
    Manages UI widgets for field selection and scale control.

    Everything here lives in the strip to the left of the maps -- FieldVisualizer's
    GridSpec starts at left=0.18 and ends at right=0.98, so that strip is the only free
    column on the figure. The widgets therefore have to share it by agreement, which is
    what the constants below are: the toggles stack down from the top, the reset button
    is pinned at the bottom, and the field selector takes the band between.

    The selector used to be centred vertically and grown symmetrically from there, which
    is fine for a handful of fields and wrong for a real catalogue: at 0.025 per entry it
    reaches down into the toggles at 19 fields and off the bottom of the figure at 40.
    It is anchored to the top of its band, and lists field groups rather than fields:
    the members of a group (one per event, for the coseismic and postseismic panels) are
    reached through a filterable event list under it, so the list stays short at any catalogue
    size.
    """

    # Left control strip: x origin and the two widths in use (the toggles and the
    # selector differ because the selector has to hold the longest event label).
    _COL_X = 0.01
    _TOGGLE_W = 0.115
    _SELECTOR_W = 0.13

    # Toggles stack downward from just under the suptitle.
    _TOGGLE_TOP = 0.890
    _TOGGLE_H = 0.035
    _TOGGLE_PITCH = 0.040
    # Slots reserved for toggles, so the selector's band does not depend on how many
    # were actually created -- create_field_selector runs before any of them.
    _TOGGLE_SLOTS = 3

    # The band left for the field selector, between the toggle stack and the reset
    # button at the bottom of the column.
    _SELECTOR_TOP = _TOGGLE_TOP - _TOGGLE_SLOTS * _TOGGLE_PITCH - 0.015
    _SELECTOR_BOTTOM = 0.09
    _ROW_H = 0.025        # preferred height per entry
    _ROW_PAD = 0.02       # padding inside the selector axes
    _LABEL_PT = 8.0       # label size at the preferred row height
    # Height kept under the group radio list for the member panel (caption, filter box,
    # event list, page buttons)
    _MEMBER_MIN_H = 0.30
    _LIST_PT = 7.5        # event list label size
    _LIST_PITCH_PT = 11.0  # event list row pitch

    def __init__(self, fig):
        """
        Initialize the widget manager.

        Parameters
        ----------
        fig : matplotlib.figure.Figure
            The figure to add widgets to
        """
        self.fig = fig
        self._field_selector = None
        self._field_selector_ax = None
        self._scale_slider = None
        self._scale_slider_ax = None
        self._reset_button = None
        self._reset_button_ax = None
        self._field_callback = None
        self._scale_callback = None
        # Which toggle slot the next checkbox takes. Counted rather than hardcoded per
        # widget because the uncertainty toggle is only created when the solution has
        # sigmas, and fixed positions left a hole in the stack when it was absent.
        self._toggle_slot = 0

    def _next_toggle_rect(self) -> List[float]:
        """Claim the next toggle slot in the left column, top-down."""
        rect = [self._COL_X,
                self._TOGGLE_TOP - self._TOGGLE_H
                - self._toggle_slot * self._TOGGLE_PITCH,
                self._TOGGLE_W, self._TOGGLE_H]
        self._toggle_slot += 1
        return rect

    def create_field_selector(
            self,
            field_names: List[str],
            callback: Callable[[int], None],
            initial_index: int = 0,
            field_groups: Optional[List[Optional[Tuple[str, str]]]] = None
    ) -> RadioButtons:
        """
        Create the field selector: a radio list of field groups and, under it, a list
        over the members of the selected group.

        A stacker catalogue has one coseismic and one postseismic panel per event, so a
        flat radio list of every field runs to sixty-odd rows in a narrow column and the
        labels shrink past legibility. Grouping keeps the radio list to the handful of
        field kinds and moves the events to a list under it that filters as you type
        (any part of the date, magnitude or id) and scrolls, which holds any number of
        events in the same space and reaches any of them directly.

        Parameters
        ----------
        field_names : List[str]
            Name of every field, indexed as the visualizer indexes its fields
        callback : Callable[[int], None]
            Called with the field index whenever the selection changes
        initial_index : int
            Initially selected field index
        field_groups : List[Optional[Tuple[str, str]]], optional
            Parallel to field_names: (group label, member label) for a field that belongs
            to a group, None for a field that is its own group under its own name.
            Groups appear in the radio list in order of their first field. Switching
            groups keeps the member label when the new group has it, so moving from an
            event's coseismic panel to the postseismic group lands on the same event.

        Returns
        -------
        RadioButtons
            The group radio widget
        """
        groups: List[str] = []
        members = {}
        for i, name in enumerate(field_names):
            entry = field_groups[i] if field_groups and i < len(field_groups) else None
            group, member = entry if entry else (name, name)
            if group not in members:
                groups.append(group)
                members[group] = []
            members[group].append((i, member))
        if not groups:
            groups, members = ['(none)'], {'(none)': [(0, '(none)')]}

        self._field_callback = callback
        self._field_names = field_names
        self._groups = groups
        self._members = members
        # Last member shown per group, so returning to a group returns to where it was
        self._group_position = {g: 0 for g in groups}
        self._active_group = None
        self._current_index = None
        self._filter_tokens: List[str] = []
        self._list_offset = 0

        # Group radio list, top-anchored in the selector band. Rows shrink only if there
        # are more groups than the band holds, which grouping makes unlikely.
        n_groups = len(groups)
        available = self._SELECTOR_TOP - self._SELECTOR_BOTTOM - self._MEMBER_MIN_H
        button_height = min(self._ROW_H, (available - self._ROW_PAD) / n_groups)
        total_height = n_groups * button_height + self._ROW_PAD
        start_y = self._SELECTOR_TOP - total_height

        self._field_selector_ax = self.fig.add_axes(
            [self._COL_X, start_y, self._SELECTOR_W, total_height],
            facecolor='lightgoldenrodyellow'
        )

        initial_group, initial_pos = self._locate(initial_index)
        self._group_position[initial_group] = initial_pos

        self._field_selector = RadioButtons(
            self._field_selector_ax,
            groups,
            active=groups.index(initial_group)
        )
        fontsize = float(np.clip(self._LABEL_PT * button_height / self._ROW_H,
                                 4.0, self._LABEL_PT))
        for label in self._field_selector.labels:
            label.set_fontsize(fontsize)

        # Member panel under the radio list, shown while the active group has more than
        # one member: a caption, a filter box, and a scrolling list of the members that
        # match the filter. Clicking a row selects it; the mouse wheel and the page
        # buttons scroll; Enter in the filter box selects the first match.
        top = start_y - 0.010
        self._member_count_text = self.fig.text(
            self._COL_X, top, '', fontsize=7, color='#444444', va='top', ha='left')
        filter_h = 0.030
        filter_y = top - 0.020 - filter_h
        self._filter_ax = self.fig.add_axes(
            [self._COL_X + 0.03, filter_y, self._SELECTOR_W - 0.03, filter_h])
        self._filter_box = TextBox(self._filter_ax, 'filter ', initial='',
                                   label_pad=0.02)
        self._filter_box.label.set_fontsize(7)
        self._filter_box.text_disp.set_fontsize(7.5)
        self._filter_box.on_text_change(self._on_filter_change)
        self._filter_box.on_submit(self._on_filter_submit)

        button_h = 0.026
        button_w = 0.03
        list_bottom = self._SELECTOR_BOTTOM + button_h + 0.006
        list_top = filter_y - 0.008
        self._list_ax = self.fig.add_axes(
            [self._COL_X, list_bottom, self._SELECTOR_W, list_top - list_bottom],
            facecolor='white')
        self._list_ax.set_xticks([])
        self._list_ax.set_yticks([])
        self._list_ax.set_navigate(False)
        self._list_artists = []

        self._prev_button_ax = self.fig.add_axes(
            [self._COL_X, self._SELECTOR_BOTTOM, button_w, button_h])
        self._next_button_ax = self.fig.add_axes(
            [self._COL_X + self._SELECTOR_W - button_w, self._SELECTOR_BOTTOM,
             button_w, button_h])
        self._prev_button = Button(self._prev_button_ax, '\u25B2', color='lightgray',
                                   hovercolor='lightblue')
        self._next_button = Button(self._next_button_ax, '\u25BC', color='lightgray',
                                   hovercolor='lightblue')
        self._prev_button.on_clicked(lambda _event: self._scroll_page(-1))
        self._next_button.on_clicked(lambda _event: self._scroll_page(+1))
        self._page_text = self.fig.text(
            self._COL_X + self._SELECTOR_W / 2, self._SELECTOR_BOTTOM + button_h / 2, '',
            fontsize=6.5, color='#444444', ha='center', va='center')

        self._list_cids = [
            self.fig.canvas.mpl_connect('button_press_event', self._on_list_click),
            self.fig.canvas.mpl_connect('scroll_event', self._on_list_scroll),
            # Rows per page follow the list's height in points, so a resized window
            # shows more or fewer of them
            self.fig.canvas.mpl_connect('resize_event', lambda _e: self._draw_list()),
        ]

        self._field_selector.on_clicked(self._on_group_clicked)
        self._show_group(initial_group, notify=False)

        return self._field_selector

    def _locate(self, field_index: int) -> Tuple[str, int]:
        """(group, position within the group) of a field index; the first field if absent."""
        for group in self._groups:
            for pos, (i, _member) in enumerate(self._members[group]):
                if i == field_index:
                    return group, pos
        return self._groups[0], 0

    def _on_group_clicked(self, group: str) -> None:
        """Radio callback. Carries the member over when the new group has the same one."""
        previous = self._active_group
        if previous is not None and previous != group:
            member = self._members[previous][self._group_position[previous]][1]
            labels = [m for _i, m in self._members[group]]
            if member in labels:
                self._group_position[group] = labels.index(member)
        self._show_group(group)

    def _show_group(self, group: str, notify: bool = True) -> None:
        """Make `group` active: show or hide the member panel and select its member."""
        self._active_group = group
        n = len(self._members[group])
        pos = int(np.clip(self._group_position[group], 0, n - 1))

        listed = n > 1
        for ax in (self._list_ax, self._filter_ax, self._prev_button_ax,
                   self._next_button_ax):
            ax.set_visible(listed)
        for button in (self._prev_button, self._next_button):
            button.set_active(listed)
        self._filter_box.set_active(listed)
        self._member_count_text.set_visible(listed)
        self._page_text.set_visible(listed)

        self._select(group, pos, notify=notify, reveal=True)

    def _matches(self) -> List[int]:
        """Positions, within the active group, of the members passing the filter. Every
        whitespace-separated filter token has to appear in the label, case-insensitive."""
        members = self._members[self._active_group]
        return [pos for pos, (_i, label) in enumerate(members)
                if all(token in label.lower() for token in self._filter_tokens)]

    def _rows_per_page(self) -> int:
        """List rows that fit the list axes at the row pitch."""
        height_pt = self._list_ax.get_position().height * self.fig.get_size_inches()[1] * 72
        return max(1, int(height_pt // self._LIST_PITCH_PT))

    def _draw_list(self) -> None:
        """Redraw the visible window of the filtered member list."""
        if self._active_group is None or not self._list_ax.get_visible():
            return
        for artist in self._list_artists:
            artist.remove()
        self._list_artists = []

        matches = self._matches()
        rows = self._rows_per_page()
        self._list_offset = int(np.clip(self._list_offset, 0, max(0, len(matches) - rows)))
        window = matches[self._list_offset:self._list_offset + rows]
        current = self._group_position[self._active_group]
        members = self._members[self._active_group]

        ax = self._list_ax
        ax.set_xlim(0, 1)
        ax.set_ylim(rows, 0)
        for row, pos in enumerate(window):
            if pos == current:
                self._list_artists.append(ax.add_patch(Rectangle(
                    (0, row), 1, 1, facecolor='#cfe2f3', edgecolor='none', zorder=1)))
            self._list_artists.append(ax.text(
                0.03, row + 0.5, members[pos][1], fontsize=self._LIST_PT, va='center',
                ha='left', zorder=2, clip_on=True,
                fontweight='bold' if pos == current else 'normal'))
        if not matches:
            self._list_artists.append(ax.text(
                0.5, 0.5, 'no match', fontsize=self._LIST_PT, color='#888888',
                ha='center', va='center'))
        # Scroll indicator on the right edge when the list does not fit
        if len(matches) > rows:
            span = rows * rows / len(matches)
            start = rows * self._list_offset / len(matches)
            self._list_artists.append(ax.add_patch(Rectangle(
                (0.975, start), 0.025, span, facecolor='#999999', edgecolor='none',
                zorder=3)))
        self._list_window = window

        n = len(members)
        if self._filter_tokens:
            self._member_count_text.set_text(
                f'{self._active_group}: {len(matches)} of {n} events match')
        else:
            self._member_count_text.set_text(f'{self._active_group}: {n} events')
        if matches:
            last = min(self._list_offset + rows, len(matches))
            self._page_text.set_text(f'{self._list_offset + 1}-{last} of {len(matches)}')
        else:
            self._page_text.set_text('')
        self.fig.canvas.draw_idle()

    def _reveal(self, pos: int) -> None:
        """Scroll so member `pos` is in the visible window, if it passes the filter."""
        matches = self._matches()
        if pos not in matches:
            return
        k = matches.index(pos)
        rows = self._rows_per_page()
        if k < self._list_offset or k >= self._list_offset + rows:
            self._list_offset = max(0, k - rows // 2)

    def _select(self, group: str, pos: int, notify: bool = True,
                reveal: bool = False) -> None:
        """Select member `pos` of `group`, redraw the list and report the field."""
        self._group_position[group] = pos
        index, _member = self._members[group][pos]
        self._current_index = index
        if reveal:
            self._reveal(pos)
        self._draw_list()
        if notify and self._field_callback is not None:
            self._field_callback(index)
        self.fig.canvas.draw_idle()

    def _on_list_click(self, event) -> None:
        """Select the clicked row."""
        if (event.inaxes is not self._list_ax or event.button != 1
                or not self._list_ax.get_visible() or event.ydata is None):
            return
        row = int(event.ydata)
        if 0 <= row < len(self._list_window):
            self._select(self._active_group, self._list_window[row])

    def _on_list_scroll(self, event) -> None:
        """Mouse wheel over the list scrolls it three rows at a time."""
        if event.inaxes is not self._list_ax or not self._list_ax.get_visible():
            return
        self._list_offset += -3 if event.button == 'up' else 3
        self._draw_list()

    def _scroll_page(self, direction: int) -> None:
        """Page buttons: scroll the list by one page less one row."""
        self._list_offset += direction * max(1, self._rows_per_page() - 1)
        self._draw_list()

    def _on_filter_change(self, text: str) -> None:
        """Narrow the list to the members whose label holds every typed token."""
        self._filter_tokens = text.lower().split()
        self._list_offset = 0
        self._reveal(self._group_position[self._active_group])
        self._draw_list()

    def _on_filter_submit(self, _text: str) -> None:
        """Enter in the filter box: select the first match, unless the current member
        already matches."""
        matches = self._matches()
        if matches and self._group_position[self._active_group] not in matches:
            self._select(self._active_group, matches[0], reveal=True)

    def create_scale_slider(
            self,
            callback: Callable[[float], None],
            initial_value: float = 50.0,
            val_min: float = 1.0,
            val_max: float = 100.0
    ) -> Slider:
        """
        Create a scale slider for adjusting vector sizes.

        Parameters
        ----------
        callback : Callable[[float], None]
            Callback function when slider value changes.
            Receives the new slider value.
        initial_value : float
            Initial slider value
        val_min, val_max : float
            Minimum and maximum slider values

        Returns
        -------
        Slider
            The created slider widget
        """
        # Position the slider at the bottom, centered
        self._scale_slider_ax = self.fig.add_axes([0.25, 0.03, 0.5, 0.025])

        self._scale_slider = Slider(
            ax=self._scale_slider_ax,
            label='Vector Scale',
            valmin=val_min,
            valmax=val_max,
            valinit=initial_value,
            valstep=0.5
        )

        self._scale_callback = callback
        self._scale_slider.on_changed(callback)

        return self._scale_slider

    def create_epoch_slider(self, callback, val_min: float, val_max: float,
                            marks=None) -> Slider:
        """Epoch slider for the panels that are evaluated at a point in time.

        Sits above the scale slider. Starts at val_max -- the last epoch any station
        observed -- because anything past that is extrapolation.
        """
        self._epoch_slider_ax = self.fig.add_axes([0.25, 0.072, 0.5, 0.022])
        self._epoch_slider = Slider(
            ax=self._epoch_slider_ax,
            label='Epoch',
            valmin=val_min,
            valmax=val_max,
            valinit=val_max,
            valstep=0.05,
            valfmt='%.2f'
        )
        # Event onsets, so the slider shows where the steps in the curve come from.
        # Drawn in the slider's own data coordinates, which run valmin..valmax.
        for mark in (marks or ()):
            if val_min <= mark <= val_max:
                self._epoch_slider_ax.axvline(mark, color='firebrick', linewidth=0.8,
                                              alpha=0.9, zorder=10, clip_on=True)

        self._epoch_callback = callback
        self._epoch_slider.on_changed(callback)
        return self._epoch_slider

    def get_epoch(self):
        """Current epoch slider value, or None when there is no epoch slider."""
        slider = getattr(self, '_epoch_slider', None)
        return slider.val if slider is not None else None

    def create_sigma_toggle(self, callback, initial: bool = False) -> CheckButtons:
        """Checkbox switching the panels between field vectors and uncertainty."""
        self._sigma_toggle_ax = self.fig.add_axes(self._next_toggle_rect())
        self._sigma_toggle_ax.set_axis_off()
        self._sigma_toggle = CheckButtons(
            ax=self._sigma_toggle_ax,
            labels=['uncertainty'],
            actives=[bool(initial)]
        )
        for label in self._sigma_toggle.labels:
            label.set_fontsize(8)
        self._sigma_callback = callback
        self._sigma_toggle.on_clicked(lambda _label: callback(self._sigma_toggle.get_status()[0]))
        return self._sigma_toggle

    def create_magnitude_toggle(self, callback, initial: bool = False) -> CheckButtons:
        """Checkbox collapsing the East/North panels into one horizontal magnitude."""
        self._magnitude_toggle_ax = self.fig.add_axes(self._next_toggle_rect())
        self._magnitude_toggle_ax.set_axis_off()
        self._magnitude_toggle = CheckButtons(
            ax=self._magnitude_toggle_ax,
            labels=['magnitude'],
            actives=[bool(initial)]
        )
        for label in self._magnitude_toggle.labels:
            label.set_fontsize(8)
        self._magnitude_callback = callback
        self._magnitude_toggle.on_clicked(
            lambda _label: callback(self._magnitude_toggle.get_status()[0]))
        return self._magnitude_toggle

    def create_unit_vector_toggle(self, callback, initial: bool = False) -> CheckButtons:
        """Checkbox drawing every arrow the same length, direction only."""
        self._unit_toggle_ax = self.fig.add_axes(self._next_toggle_rect())
        self._unit_toggle_ax.set_axis_off()
        self._unit_toggle = CheckButtons(
            ax=self._unit_toggle_ax,
            labels=['unit vectors'],
            actives=[bool(initial)]
        )
        for label in self._unit_toggle.labels:
            label.set_fontsize(8)
        self._unit_callback = callback
        self._unit_toggle.on_clicked(
            lambda _label: callback(self._unit_toggle.get_status()[0]))
        return self._unit_toggle

    def get_scale_factor(self) -> float:
        """Get the current scale factor from slider value."""
        if self._scale_slider is not None:
            return self._scale_slider.val * 10 / 50
        return 10.0

    def get_selected_field_index(self) -> int:
        """Get the index of the currently selected field."""
        if self._field_selector is not None and self._current_index is not None:
            return self._current_index
        return 0

    def set_selected_field(self, index: int) -> None:
        """
        Programmatically select a field.

        Parameters
        ----------
        index : int
            Index of the field to select
        """
        if self._field_selector is not None and 0 <= index < len(self._field_names):
            group, pos = self._locate(index)
            self._group_position[group] = pos
            # Clear the active group so the radio callback does not carry the previous
            # group's member over onto the position just set
            self._active_group = None
            self._field_selector.set_active(self._groups.index(group))

    def create_reset_button(
            self,
            callback: Callable[[], None]
    ) -> Button:
        """
        Create a Reset View button.

        Parameters
        ----------
        callback : Callable[[], None]
            Callback function when button is clicked.

        Returns
        -------
        Button
            The created button widget
        """
        # Position the button at the bottom left
        self._reset_button_ax = self.fig.add_axes([self._COL_X, 0.03, 0.08, 0.03])

        self._reset_button = Button(
            self._reset_button_ax,
            'Reset View',
            color='lightgray',
            hovercolor='lightblue'
        )
        self._reset_button.label.set_fontsize(8)

        self._reset_button.on_clicked(lambda event: callback())

        return self._reset_button

    def cleanup(self) -> None:
        """Remove all widgets."""
        if self._field_selector_ax is not None:
            self._field_selector_ax.remove()
            self._field_selector_ax = None
            self._field_selector = None

        for cid in getattr(self, '_list_cids', []):
            self.fig.canvas.mpl_disconnect(cid)
        self._list_cids = []
        if getattr(self, '_filter_box', None) is not None:
            self._filter_box.disconnect_events()
            self._filter_box = None
        for name in ('_prev_button_ax', '_next_button_ax', '_list_ax', '_filter_ax'):
            if getattr(self, name, None) is not None:
                getattr(self, name).remove()
                setattr(self, name, None)
        for name in ('_member_count_text', '_page_text'):
            if getattr(self, name, None) is not None:
                getattr(self, name).remove()
                setattr(self, name, None)

        if self._scale_slider_ax is not None:
            self._scale_slider_ax.remove()
            self._scale_slider_ax = None
            self._scale_slider = None

        if self._reset_button_ax is not None:
            self._reset_button_ax.remove()
            self._reset_button_ax = None
            self._reset_button = None
