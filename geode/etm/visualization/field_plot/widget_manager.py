"""
Widget manager for field plot UI controls.
"""

import numpy as np
from matplotlib.widgets import RadioButtons, Slider, Button, CheckButtons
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
    It is now anchored to the top of its band and shrinks its rows to fit.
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
            initial_index: int = 0
    ) -> RadioButtons:
        """
        Create a RadioButtons-based field selector.

        Parameters
        ----------
        field_names : List[str]
            List of field names to display
        callback : Callable[[int], None]
            Callback function when field selection changes.
            Receives the index of the selected field.
        initial_index : int
            Initially selected field index

        Returns
        -------
        RadioButtons
            The created radio button widget
        """
        n_fields = max(len(field_names), 1)

        # Fit the entries into the band between the toggle stack and the reset button,
        # shrinking the rows when the catalogue is larger than the band allows. The
        # alternative -- keeping 0.025 per row and letting the axes grow -- is what put
        # the selector on top of the toggles and, past about 40 events, off the figure.
        available = self._SELECTOR_TOP - self._SELECTOR_BOTTOM
        button_height = min(self._ROW_H,
                            (available - self._ROW_PAD) / n_fields)
        total_height = n_fields * button_height + self._ROW_PAD

        # Top-anchored, not centred: the list then starts in the same place whatever the
        # catalogue size, and cannot reach the reset button below it.
        start_y = self._SELECTOR_TOP - total_height

        # Create the axis for radio buttons
        self._field_selector_ax = self.fig.add_axes(
            [self._COL_X, start_y, self._SELECTOR_W, total_height],
            facecolor='lightgoldenrodyellow'
        )

        # Create radio buttons
        self._field_selector = RadioButtons(
            self._field_selector_ax,
            field_names,
            active=initial_index
        )

        # Scale the labels with the rows. RadioButtons spaces its labels evenly over the
        # axes, so once the rows are compressed a fixed 8 pt overlaps its neighbours.
        fontsize = float(np.clip(self._LABEL_PT * button_height / self._ROW_H,
                                 4.0, self._LABEL_PT))
        for label in self._field_selector.labels:
            label.set_fontsize(fontsize)

        # Store the callback with index translation
        self._field_callback = callback
        self._field_names = field_names

        def on_select(label):
            idx = field_names.index(label)
            callback(idx)

        self._field_selector.on_clicked(on_select)

        return self._field_selector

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
        if self._field_selector is not None:
            return self._field_names.index(self._field_selector.value_selected)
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
            self._field_selector.set_active(index)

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

        if self._scale_slider_ax is not None:
            self._scale_slider_ax.remove()
            self._scale_slider_ax = None
            self._scale_slider = None

        if self._reset_button_ax is not None:
            self._reset_button_ax.remove()
            self._reset_button_ax = None
            self._reset_button = None
