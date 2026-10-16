'use strict';

'require view';
'require fs';
'require ui';


function parseStatus(output) {
    output = output || '';

    return {
        available:
            /Available:\s*yes/i.test(output),

        boot:
            /Boot:\s*enabled/i.test(output)
                ? 'enabled'
                : /Boot:\s*disabled/i.test(output)
                    ? 'disabled'
                    : 'unavailable',

        runtime:
            /Runtime:\s*running/i.test(output)
                ? 'running'
                : /Runtime:\s*stopped/i.test(output)
                    ? 'stopped'
                    : 'unavailable'
    };
}


function setFeedback(kind, message, detail) {
    var box =
        document.getElementById(
            'watchcat-service-feedback'
        );

    if (!box)
        return;

    while (box.firstChild)
        box.removeChild(box.firstChild);

    var labelText;
    var labelClass;

    switch (kind) {
    case 'success':
        labelText = _('Applied');
        labelClass = 'label success';
        break;

    case 'error':
        labelText = _('Error');
        labelClass = 'label warning';
        break;

    case 'working':
        labelText = _('Applying');
        labelClass = 'label';
        break;

    default:
        labelText = _('Notice');
        labelClass = 'label';
        break;
    }

    box.appendChild(
        E(
            'span',
            {
                'class': labelClass
            },
            labelText
        )
    );

    box.appendChild(
        document.createTextNode(
            '  ' + message
        )
    );

    if (detail) {
        box.appendChild(
            E(
                'pre',
                {
                    'style':
                        'white-space:pre-wrap;' +
                        'margin:.75em 0 0 0;'
                },
                detail
            )
        );
    }

    box.style.display = 'block';
}


function storeFeedback(message) {
    try {
        window.sessionStorage.setItem(
            'watchcat-service-feedback',
            message
        );
    }
    catch (e) {
        /* Non-fatal. */
    }
}


function restoreFeedback() {
    var message = null;

    try {
        message =
            window.sessionStorage.getItem(
                'watchcat-service-feedback'
            );

        window.sessionStorage.removeItem(
            'watchcat-service-feedback'
        );
    }
    catch (e) {
        /* Non-fatal. */
    }

    if (message)
        setFeedback(
            'success',
            message
        );
}


/*
 * Align an interactive control to the actual rendered
 * content position of a span inside a LuCI paragraph.
 *
 * This avoids theme-specific hard-coded margins:
 *
 *   Argon
 *   Aurora
 *   Material
 *   OpenWrt themes
 *
 * can all have slightly different section / paragraph
 * padding and margins.
 */
function alignControlToAnchor(anchorId, controlId) {
    var anchor =
        document.getElementById(anchorId);

    var control =
        document.getElementById(controlId);

    if (!anchor || !control)
        return;

    control.style.marginInlineStart = '0px';

    window.requestAnimationFrame(function() {
        var targetLeft =
            anchor.getBoundingClientRect().left;

        var currentLeft =
            control.getBoundingClientRect().left;

        var delta =
            Math.round(
                targetLeft - currentLeft
            );

        /*
         * Only compensate plausible theme layout offsets.
         * Do not allow a future DOM/layout change to create
         * an unexpectedly huge margin.
         */
        if (delta > 1 && delta < 64)
            control.style.marginInlineStart =
                delta + 'px';
    });
}


function alignServiceControls() {
    alignControlToAnchor(
        'watchcat-service-boot-anchor',
        'watchcat-service-boot-segment'
    );

    alignControlToAnchor(
        'watchcat-service-runtime-anchor',
        'watchcat-service-runtime-actions'
    );
}


return view.extend({
    available: false,

    actualBoot: 'unavailable',
    pendingBoot: 'unavailable',

    runtime: 'unavailable',


    /*
     * No standalone Save button.
     *
     * Selecting boot enabled / disabled only stages the
     * desired value.
     *
     * LuCI provides its native:
     *
     *   Save & Apply
     *   Force / unchecked apply
     *   Reset
     */
    handleSave: null,


    load: function() {
        return fs.exec(
            '/usr/sbin/watchcat-service-control',
            [ 'status' ]
        ).catch(function(err) {
            return {
                code: 1,
                stdout: '',
                stderr: String(err)
            };
        });
    },


    updateBootSegment: function() {
        var enable =
            document.getElementById(
                'watchcat-service-enable'
            );

        var disable =
            document.getElementById(
                'watchcat-service-disable'
            );

        if (!enable || !disable)
            return;

        var selected =
            this.pendingBoot;

        enable.setAttribute(
            'aria-checked',
            selected === 'enabled'
                ? 'true'
                : 'false'
        );

        disable.setAttribute(
            'aria-checked',
            selected === 'disabled'
                ? 'true'
                : 'false'
        );

        enable.className =
            'btn ' +
            (
                selected === 'enabled'
                    ? 'cbi-button-positive'
                    : 'cbi-button-neutral'
            );

        disable.className =
            'btn ' +
            (
                selected === 'disabled'
                    ? 'cbi-button-positive'
                    : 'cbi-button-neutral'
            );
    },


    handleSelectBoot: function(which, ev) {
        if (ev)
            ev.preventDefault();

        if (!this.available)
            return false;

        if (
            which !== 'enabled' &&
            which !== 'disabled'
        )
            return false;

        /*
         * Stage only.
         * Do not change the init script yet.
         */
        this.pendingBoot =
            which;

        this.updateBootSegment();

        var feedback =
            document.getElementById(
                'watchcat-service-feedback'
            );

        if (feedback)
            feedback.style.display = 'none';

        return false;
    },


    /*
     * Native LuCI Save & Apply handler.
     *
     * This changes only boot-time autostart.
     * It deliberately does NOT start or stop the currently
     * running watchcat service.
     */
    handleSaveApply: function(ev, applyMode) {
        var self =
            this;

        var target =
            this.pendingBoot;

        var forceApply =
            String(applyMode) === '1';

        if (!this.available) {
            setFeedback(
                'error',
                _('watchcat is not available.')
            );

            return Promise.resolve();
        }

        if (
            target !== 'enabled' &&
            target !== 'disabled'
        ) {
            setFeedback(
                'error',
                _('Unknown boot state.')
            );

            return Promise.resolve();
        }

        if (
            !forceApply &&
            target === this.actualBoot
        ) {
            setFeedback(
                'info',
                _('No boot setting change to apply.')
            );

            return Promise.resolve();
        }

        var action =
            target === 'enabled'
                ? 'enable'
                : 'disable';

        var label =
            target === 'enabled'
                ? _('Enabled at boot')
                : _('Disabled at boot');

        setFeedback(
            'working',
            _('Applying boot setting...')
        );

        return fs.exec(
            '/usr/sbin/watchcat-service-control',
            [ action ]
        ).then(function(res) {

            if (
                !res ||
                res.code !== 0
            ) {
                setFeedback(
                    'error',
                    _('Failed to change the boot setting.'),
                    (
                        res &&
                        (
                            res.stderr ||
                            res.stdout
                        )
                    ) ||
                    _('Unknown error')
                );

                return;
            }

            self.actualBoot =
                target;

            self.pendingBoot =
                target;

            storeFeedback(
                _('Boot setting changed to ') +
                label +
                '.'
            );

            window.location.reload();

        }).catch(function(err) {

            setFeedback(
                'error',
                _('Failed to change the boot setting.'),
                String(err)
            );
        });
    },


    /*
     * Native LuCI Reset button.
     *
     * Discard only the staged boot setting.
     */
    handleReset: function(ev) {
        if (ev)
            ev.preventDefault();

        this.pendingBoot =
            this.actualBoot;

        this.updateBootSegment();

        var feedback =
            document.getElementById(
                'watchcat-service-feedback'
            );

        if (feedback)
            feedback.style.display = 'none';

        return Promise.resolve();
    },


    /*
     * Runtime actions are immediate.
     *
     * They do NOT modify the boot-time enable/disable state.
     */
    handleRuntimeAction: function(action, ev) {
        if (ev)
            ev.preventDefault();

        if (!this.available) {
            setFeedback(
                'error',
                _('watchcat is not available.')
            );

            return Promise.resolve();
        }

        var actionLabel =
            action === 'start'
                ? _('Start')
                : action === 'stop'
                    ? _('Stop')
                    : _('Restart');

        setFeedback(
            'working',
            actionLabel +
                ' watchcat...'
        );

        return fs.exec(
            '/usr/sbin/watchcat-service-control',
            [ action ]
        ).then(function(res) {

            if (
                !res ||
                res.code !== 0
            ) {
                setFeedback(
                    'error',
                    actionLabel +
                        ' watchcat ' +
                        _('failed.'),
                    (
                        res &&
                        (
                            res.stderr ||
                            res.stdout
                        )
                    ) ||
                    _('Unknown error')
                );

                return;
            }

            var resultText =
                action === 'start'
                    ? _('watchcat started.')
                    : action === 'stop'
                        ? _('watchcat stopped.')
                        : _('watchcat restarted.');

            storeFeedback(
                resultText
            );

            window.location.reload();

        }).catch(function(err) {

            setFeedback(
                'error',
                actionLabel +
                    ' watchcat ' +
                    _('failed.'),
                String(err)
            );
        });
    },


    render: function(status) {
        var parsed =
            parseStatus(
                status && status.stdout
                    ? status.stdout
                    : ''
            );

        var self =
            this;

        this.available =
            parsed.available;

        this.actualBoot =
            parsed.boot;

        this.pendingBoot =
            parsed.boot;

        this.runtime =
            parsed.runtime;

        /*
         * Run after LuCI has inserted the view into the DOM.
         */
        window.setTimeout(
            function() {
                alignServiceControls();
                restoreFeedback();
            },
            0
        );


        function bootButton(
            which,
            text,
            left
        ) {
            var active =
                self.pendingBoot === which;

            return E(
                'button',
                {
                    'id':
                        'watchcat-service-' +
                        (
                            which === 'enabled'
                                ? 'enable'
                                : 'disable'
                        ),

                    'type':
                        'button',

                    'role':
                        'radio',

                    'aria-checked':
                        active
                            ? 'true'
                            : 'false',

                    'disabled':
                        self.available
                            ? null
                            : 'disabled',

                    'class':
                        'btn ' +
                        (
                            active
                                ? 'cbi-button-positive'
                                : 'cbi-button-neutral'
                        ),

                    'style':
                        left
                            ? (
                                'margin:0;' +
                                'min-width:9em;' +
                                'border-radius:.375em 0 0 .375em;'
                              )
                            : (
                                'margin:0;' +
                                'margin-left:-1px;' +
                                'min-width:9em;' +
                                'border-radius:0 .375em .375em 0;'
                              ),

                    'click':
                        ui.createHandlerFn(
                            self,
                            'handleSelectBoot',
                            which
                        )
                },

                text
            );
        }


        function actionButton(
            action,
            text,
            positive,
            disabled
        ) {
            return E(
                'button',
                {
                    'type':
                        'button',

                    'class':
                        'cbi-button ' +
                        (
                            positive
                                ? 'cbi-button-positive'
                                : 'cbi-button-action'
                        ),

                    'disabled':
                        disabled
                            ? 'disabled'
                            : null,

                    'style':
                        'margin-right:.5em;',

                    'click':
                        ui.createHandlerFn(
                            self,
                            'handleRuntimeAction',
                            action
                        )
                },

                text
            );
        }


        var bootLabel =
            !parsed.available
                ? _('Unavailable')
                : parsed.boot === 'enabled'
                    ? _('Enabled')
                    : parsed.boot === 'disabled'
                        ? _('Disabled')
                        : _('Unknown');

        var bootClass =
            parsed.available &&
            parsed.boot === 'enabled'
                ? 'label success'
                : 'label warning';


        var runtimeLabel =
            !parsed.available
                ? _('Unavailable')
                : parsed.runtime === 'running'
                    ? _('Running')
                    : parsed.runtime === 'stopped'
                        ? _('Stopped')
                        : _('Unknown');

        var runtimeClass =
            parsed.available &&
            parsed.runtime === 'running'
                ? 'label success'
                : 'label warning';


        return E(
            'div',
            {
                'class':
                    'cbi-map'
            },
            [
                E(
                    'h2',
                    {},
                    _(
                        'Watchcat - Service Control'
                    )
                ),


                E(
                    'div',
                    {
                        'class':
                            'cbi-map-descr'
                    },
                    _(
                        'Control watchcat boot-time autostart and its current runtime state. Boot settings are applied with Save & Apply; Start, Stop and Restart take effect immediately.'
                    )
                ),


                E(
                    'div',
                    {
                        'class':
                            'cbi-section'
                    },
                    [
                        E(
                            'h3',
                            {},
                            _('Boot autostart')
                        ),


                        E(
                            'p',
                            {},
                            E(
                                'span',
                                {
                                    'id':
                                        'watchcat-service-boot-anchor'
                                },
                                [
                                    document.createTextNode(
                                        _('Current status:') +
                                        ' '
                                    ),

                                    E(
                                        'span',
                                        {
                                            'class':
                                                bootClass
                                        },
                                        bootLabel
                                    )
                                ]
                            )
                        ),


                        E(
                            'div',
                            {
                                'id':
                                    'watchcat-service-boot-segment',

                                'role':
                                    'radiogroup',

                                'aria-label':
                                    _(
                                        'watchcat boot autostart'
                                    ),

                                'style':
                                    'display:inline-flex;' +
                                    'align-items:stretch;' +
                                    'max-width:100%;' +
                                    'margin-top:.5em;' +
                                    'margin-bottom:.75em;'
                            },
                            [
                                bootButton(
                                    'enabled',
                                    _('Enable at boot'),
                                    true
                                ),

                                bootButton(
                                    'disabled',
                                    _('Disable at boot'),
                                    false
                                )
                            ]
                        ),


                        E(
                            'div',
                            {
                                'class':
                                    'cbi-section-descr'
                            },
                            _(
                                'This setting only controls whether watchcat starts automatically on the next boot. It does not start or stop the service in the current session.'
                            )
                        )
                    ]
                ),


                E(
                    'div',
                    {
                        'class':
                            'cbi-section'
                    },
                    [
                        E(
                            'h3',
                            {},
                            _('Current runtime state')
                        ),


                        E(
                            'p',
                            {},
                            E(
                                'span',
                                {
                                    'id':
                                        'watchcat-service-runtime-anchor'
                                },
                                [
                                    document.createTextNode(
                                        _('Current status:') +
                                        ' '
                                    ),

                                    E(
                                        'span',
                                        {
                                            'class':
                                                runtimeClass
                                        },
                                        runtimeLabel
                                    )
                                ]
                            )
                        ),


                        /*
                         * Do not use a bare <p> for the action row.
                         *
                         * Argon / Aurora have different default
                         * paragraph margins. Explicit spacing here
                         * keeps the two themes visually consistent.
                         */
                        E(
                            'div',
                            {
                                'id':
                                    'watchcat-service-runtime-actions',

                                'style':
                                    'display:flex;' +
                                    'align-items:center;' +
                                    'flex-wrap:wrap;' +
                                    'margin-top:.75em;' +
                                    'margin-bottom:1em;'
                            },
                            [
                                actionButton(
                                    'start',
                                    _('Start'),
                                    true,
                                    !parsed.available ||
                                    parsed.runtime === 'running'
                                ),

                                actionButton(
                                    'stop',
                                    _('Stop'),
                                    false,
                                    !parsed.available ||
                                    parsed.runtime === 'stopped'
                                ),

                                actionButton(
                                    'restart',
                                    _('Restart'),
                                    false,
                                    !parsed.available
                                )
                            ]
                        ),


                        E(
                            'div',
                            {
                                'class':
                                    'cbi-section-descr'
                            },
                            _(
                                'Stop only affects the current session. If boot autostart remains enabled, watchcat will start again after the router is rebooted.'
                            )
                        )
                    ]
                ),


                E(
                    'div',
                    {
                        'id':
                            'watchcat-service-feedback',

                        'class':
                            'cbi-section-descr',

                        'style':
                            'display:none;' +
                            'margin-top:.5em;' +
                            'margin-bottom:1.25em;'
                    }
                )
            ]
        );
    }
});
