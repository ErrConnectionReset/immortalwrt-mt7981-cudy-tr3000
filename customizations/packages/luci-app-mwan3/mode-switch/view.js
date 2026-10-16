'use strict';

'require view';
'require fs';
'require ui';


function parseStatus(output) {
    var data = {};

    (output || '')
        .split(/\r?\n/)
        .forEach(function(line) {
            var pos =
                line.indexOf('=');

            if (pos <= 0)
                return;

            data[line.substring(0, pos)] =
                line.substring(pos + 1);
        });

    return {
        available:
            data.Available === 'yes',

        ready:
            data.Ready === 'yes',

        partial:
            data.Partial === 'yes',

        service:
            data.Service || 'unavailable',

        mode:
            data.Mode || 'unconfigured',

        reason:
            data.Reason || '',

        ipv4: {
            state:
                data.IPv4State || 'unavailable',

            rule:
                data.IPv4Rule || '',

            failover:
                data.IPv4Failover || '',

            balance:
                data.IPv4Balance || '',

            followers:
                data.IPv4Followers || '0'
        },

        ipv6: {
            state:
                data.IPv6State || 'unavailable',

            rule:
                data.IPv6Rule || '',

            failover:
                data.IPv6Failover || '',

            balance:
                data.IPv6Balance || '',

            followers:
                data.IPv6Followers || '0'
        }
    };
}


function modeLabel(mode) {
    switch (mode) {
    case 'failover':
        return _('Failover');

    case 'balance':
        return _('Load Balancing');

    case 'mixed':
        return _('Mixed / Custom');

    case 'unconfigured':
        return _('Unconfigured');

    default:
        return _('Unknown');
    }
}


function stateLabel(state) {
    switch (state) {
    case 'ready':
        return _('Ready');

    case 'no-rule':
        return _('No default rule detected');

    case 'ambiguous-rule':
        return _('Multiple default rules detected');

    case 'no-pair':
        return _(
            'No compatible policy pair detected'
        );

    case 'ambiguous-pair':
        return _(
            'Multiple compatible policy pairs detected'
        );

    default:
        return _('Unavailable');
    }
}


function format1(text, value) {
    return text.replace('%s', value);
}


function setFeedback(kind, message, detail) {
    var box =
        document.getElementById(
            'mwan3-mode-feedback'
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
                'class':
                    labelClass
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

    box.style.display =
        'block';
}


function storeFeedback(message) {
    try {
        window.sessionStorage.setItem(
            'mwan3-mode-feedback',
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
                'mwan3-mode-feedback'
            );

        window.sessionStorage.removeItem(
            'mwan3-mode-feedback'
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


function alignSegmentToContent() {
    var anchor =
        document.getElementById(
            'mwan3-mode-status-anchor'
        );

    var segment =
        document.getElementById(
            'mwan3-mode-segment'
        );

    if (!anchor || !segment)
        return;

    segment.style.marginInlineStart =
        '0px';

    window.requestAnimationFrame(
        function() {

            var targetLeft =
                anchor
                    .getBoundingClientRect()
                    .left;

            var currentLeft =
                segment
                    .getBoundingClientRect()
                    .left;

            var delta =
                Math.round(
                    targetLeft -
                    currentLeft
                );

            if (
                delta > 1 &&
                delta < 64
            ) {
                segment.style.marginInlineStart =
                    delta + 'px';
            }
        }
    );
}


function mappingDescription(
    family,
    info
) {
    if (info.state !== 'ready') {
        return E(
            'div',
            {
                'class':
                    'cbi-section-descr',

                'style':
                    'margin-bottom:.75em;'
            },
            [
                E(
                    'strong',
                    {},
                    family + ': '
                ),

                E(
                    'span',
                    {
                        'class':
                            'label warning'
                    },
                    stateLabel(
                        info.state
                    )
                )
            ]
        );
    }

    return E(
        'div',
        {
            'class':
                'cbi-section-descr',

            'style':
                'margin-bottom:.9em;'
        },
        [
            E(
                'p',
                {
                    'style':
                        'margin:.25em 0;'
                },
                [
                    E(
                        'strong',
                        {},
                        family
                    ),

                    document.createTextNode(
                        '  '
                    ),

                    E(
                        'span',
                        {
                            'class':
                                'label success'
                        },
                        _('Ready')
                    )
                ]
            ),

            E(
                'p',
                {
                    'style':
                        'margin:.25em 0;'
                },
                _(
                    'Default rule'
                ) +
                ': ' +
                info.rule
            ),

            E(
                'p',
                {
                    'style':
                        'margin:.25em 0;'
                },
                _(
                    'Failover policy'
                ) +
                ': ' +
                info.failover
            ),

            E(
                'p',
                {
                    'style':
                        'margin:.25em 0;'
                },
                _(
                    'Load-balancing policy'
                ) +
                ': ' +
                info.balance
            ),

            E(
                'p',
                {
                    'style':
                        'margin:.25em 0;'
                },
                _(
                    'Sticky follower rules'
                ) +
                ': ' +
                info.followers
            )
        ]
    );
}


return view.extend({
    actualMode:
        'unconfigured',

    pendingMode:
        'unconfigured',

    ready:
        false,

    available:
        false,

    serviceState:
        'unavailable',


    /*
     * No standalone Save button.
     *
     * LuCI provides:
     *
     *   Save & Apply
     *   Force Apply
     *   Reset
     */
    handleSave:
        null,


    load: function() {
        return fs.exec(
            '/usr/sbin/mwan3-mode',
            [ 'status' ]
        ).catch(
            function(err) {
                return {
                    code: 1,
                    stdout: '',
                    stderr:
                        String(err)
                };
            }
        );
    },


    updateSegment: function() {
        var failover =
            document.getElementById(
                'mwan3-mode-failover'
            );

        var balance =
            document.getElementById(
                'mwan3-mode-balance'
            );

        if (
            !failover ||
            !balance
        )
            return;

        var selected =
            this.pendingMode;


        failover.setAttribute(
            'aria-checked',
            selected === 'failover'
                ? 'true'
                : 'false'
        );

        balance.setAttribute(
            'aria-checked',
            selected === 'balance'
                ? 'true'
                : 'false'
        );


        failover.className =
            'btn ' +
            (
                selected === 'failover'
                    ? 'cbi-button-positive'
                    : 'cbi-button-neutral'
            );

        balance.className =
            'btn ' +
            (
                selected === 'balance'
                    ? 'cbi-button-positive'
                    : 'cbi-button-neutral'
            );


        failover.disabled =
            !this.ready;

        balance.disabled =
            !this.ready;
    },


    handleSelectMode:
        function(mode, ev) {

        if (ev)
            ev.preventDefault();

        if (!this.ready)
            return false;

        if (
            mode !== 'failover' &&
            mode !== 'balance'
        )
            return false;

        this.pendingMode =
            mode;

        this.updateSegment();

        var feedback =
            document.getElementById(
                'mwan3-mode-feedback'
            );

        if (feedback)
            feedback.style.display =
                'none';

        return false;
    },


    handleSaveApply:
        function(ev, applyMode) {

        var self =
            this;

        var target =
            this.pendingMode;

        var forceApply =
            String(applyMode) === '1';


        if (
            !this.available ||
            !this.ready
        ) {
            setFeedback(
                'error',
                _(
                    'Mode switching is unavailable until a safe mapping can be detected.'
                )
            );

            return Promise.resolve();
        }


        if (
            target !== 'failover' &&
            target !== 'balance'
        ) {
            setFeedback(
                'error',
                _(
                    'Select a target mode first.'
                )
            );

            return Promise.resolve();
        }


        if (
            !forceApply &&
            target ===
                this.actualMode
        ) {
            setFeedback(
                'info',
                _(
                    'No mode change to apply.'
                )
            );

            return Promise.resolve();
        }


        var label =
            modeLabel(target);


        setFeedback(
            'working',
            format1(
                _(
                    'Applying %s ...'
                ),
                label
            )
        );


        return fs.exec(
            '/usr/sbin/mwan3-mode',
            [ target ]
        ).then(
            function(res) {

                if (
                    !res ||
                    res.code !== 0
                ) {
                    var output =
                        (
                            res &&
                            (
                                res.stderr ||
                                res.stdout
                            )
                        ) ||
                        _(
                            'Unknown error'
                        );

                    setFeedback(
                        'error',
                        format1(
                            _(
                                'Failed to switch to %s.'
                            ),
                            label
                        ),
                        output
                    );

                    return;
                }


                self.actualMode =
                    target;

                self.pendingMode =
                    target;


                if (
                    /ServiceAction=stopped-preserved/
                        .test(
                            res.stdout || ''
                        )
                ) {
                    storeFeedback(
                        format1(
                            _(
                                'Switched to %s. mwan3 remains stopped.'
                            ),
                            label
                        )
                    );
                }
                else {
                    storeFeedback(
                        format1(
                            target ===
                                self.actualMode
                                ? _(
                                    'Switched to %s.'
                                  )
                                : _(
                                    'Switched to %s.'
                                  ),
                            label
                        )
                    );
                }


                window.location.reload();
            }
        ).catch(
            function(err) {

                setFeedback(
                    'error',
                    format1(
                        _(
                            'Failed to switch to %s.'
                        ),
                        label
                    ),
                    String(err)
                );
            }
        );
    },


    handleReset:
        function(ev) {

        if (ev)
            ev.preventDefault();

        this.pendingMode =
            this.actualMode;

        this.updateSegment();

        var feedback =
            document.getElementById(
                'mwan3-mode-feedback'
            );

        if (feedback)
            feedback.style.display =
                'none';

        return Promise.resolve();
    },


    render: function(status) {
        var parsed =
            parseStatus(
                status &&
                status.stdout
                    ? status.stdout
                    : ''
            );

        var self =
            this;


        this.available =
            parsed.available;

        this.ready =
            parsed.ready;

        this.serviceState =
            parsed.service;

        this.actualMode =
            parsed.mode;

        this.pendingMode =
            parsed.mode;


        window.setTimeout(
            function() {
                alignSegmentToContent();
                self.updateSegment();
                restoreFeedback();
            },
            0
        );


        function button(which) {
            var active =
                self.pendingMode ===
                which;

            return E(
                'button',
                {
                    'id':
                        'mwan3-mode-' +
                        which,

                    'type':
                        'button',

                    'role':
                        'radio',

                    'aria-checked':
                        active
                            ? 'true'
                            : 'false',

                    'disabled':
                        self.ready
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
                        which ===
                        'failover'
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
                            'handleSelectMode',
                            which
                        )
                },

                modeLabel(which)
            );
        }


        var statusClass =
            parsed.mode ===
                'failover' ||
            parsed.mode ===
                'balance'
                ? 'label success'
                : 'label warning';


        var notices = [];


        if (!parsed.available) {
            notices.push(
                E(
                    'p',
                    {},
                    [
                        E(
                            'span',
                            {
                                'class':
                                    'label warning'
                            },
                            _('Unavailable')
                        ),

                        document.createTextNode(
                            '  ' +
                            _(
                                'The mwan3 backend is not available.'
                            )
                        )
                    ]
                )
            );
        }
        else if (!parsed.ready) {
            notices.push(
                E(
                    'p',
                    {},
                    [
                        E(
                            'span',
                            {
                                'class':
                                    'label warning'
                            },
                            _('Notice')
                        ),

                        document.createTextNode(
                            '  ' +
                            _(
                                'Mode switching is unavailable until a safe mapping can be detected.'
                            )
                        )
                    ]
                )
            );
        }


        if (
            parsed.ready &&
            parsed.partial
        ) {
            notices.push(
                E(
                    'p',
                    {},
                    [
                        E(
                            'span',
                            {
                                'class':
                                    'label warning'
                            },
                            _('Notice')
                        ),

                        document.createTextNode(
                            '  ' +
                            _(
                                'Only one address family has a safe mapping. The other family will be left unchanged.'
                            )
                        )
                    ]
                )
            );
        }


        if (
            parsed.available &&
            parsed.service ===
                'stopped'
        ) {
            notices.push(
                E(
                    'p',
                    {},
                    [
                        E(
                            'span',
                            {
                                'class':
                                    'label warning'
                            },
                            _('Notice')
                        ),

                        document.createTextNode(
                            '  ' +
                            _(
                                'mwan3 is stopped. Applying a mode will save the configuration without starting the service.'
                            )
                        )
                    ]
                )
            );
        }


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
                        'MultiWAN Manager - Mode Switch'
                    )
                ),


                E(
                    'div',
                    {
                        'class':
                            'cbi-map-descr'
                    },
                    _(
                        'Automatically detect compatible failover and load-balancing policies and switch the default routing mode safely.'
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
                            _(
                                'Current mode'
                            )
                        ),


                        E(
                            'p',
                            {},
                            E(
                                'span',
                                {
                                    'id':
                                        'mwan3-mode-status-anchor',

                                    'class':
                                        statusClass
                                },
                                modeLabel(
                                    parsed.mode
                                )
                            )
                        ),


                        E(
                            'div',
                            {
                                'id':
                                    'mwan3-mode-segment',

                                'role':
                                    'radiogroup',

                                'aria-label':
                                    _(
                                        'MultiWAN mode'
                                    ),

                                'style':
                                    'display:inline-flex;' +
                                    'align-items:stretch;' +
                                    'max-width:100%;' +
                                    'margin-top:.5em;' +
                                    'margin-bottom:.75em;'
                            },
                            [
                                button(
                                    'failover'
                                ),

                                button(
                                    'balance'
                                )
                            ]
                        ),


                        E(
                            'div',
                            {
                                'id':
                                    'mwan3-mode-feedback',

                                'class':
                                    'cbi-section-descr',

                                'style':
                                    'display:none;' +
                                    'margin-top:.25em;' +
                                    'margin-bottom:1.25em;'
                            }
                        ),


                        E(
                            'div',
                            {
                                'class':
                                    'cbi-section-descr'
                            },
                            notices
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
                            _(
                                'Detected mapping'
                            )
                        ),


                        mappingDescription(
                            'IPv4',
                            parsed.ipv4
                        ),


                        mappingDescription(
                            'IPv6',
                            parsed.ipv6
                        ),


                        E(
                            'div',
                            {
                                'class':
                                    'cbi-section-descr',

                                'style':
                                    'margin-top:1em;'
                            },
                            _(
                                'Only automatically detected default rules and coupled sticky rules are changed. Other custom rules are left untouched.'
                            )
                        )
                    ]
                )
            ]
        );
    }
});
