(function () {
  "use strict";

  var HOST_TOKEN_PREFIX = "table_sync_host_token_";
  var PARTICIPANT_TOKEN_PREFIX = "table_sync_participant_tokens_";
  var POLL_INTERVAL_MS = 4000;
  var API_BASE = "https://f5qn9pyllk.execute-api.ap-southeast-2.amazonaws.com/Prod";

  var state = {
    activePlan: null,
    alerts: [],
    storageMode: "In-Memory Mode",
    geoProviderLabel: "OpenStreetMap (Local)",
    activeTab: "fairness",
    hostToken: "",
    participantTokens: {},
    editingParticipantId: null,
    editingHero: false,
    joinFormOpen: false,
    suggestionFormOpen: false,
    sharePopoverOpen: false,
    sectionOpen: {
      people: true,
      venue: true,
      timeline: true,
      traffic: false,
      notes: true,
    },
    userLocation: null,
    lastRenderKey: "",
    pollTimerId: null,
  };

  var elements = {
    roomBadges: document.getElementById("room-badges"),
    occasionBadge: document.getElementById("occasion-badge"),
    roomIdBadge: document.getElementById("room-id-badge"),
    lockStatePill: document.getElementById("lock-state-pill"),
    liveClockBadge: document.getElementById("live-clock-badge"),
    geoProviderBadge: document.getElementById("geo-provider-badge"),
    storageBadge: document.getElementById("storage-badge"),
    copyInviteBtn: document.getElementById("copy-invite-btn"),
    sharePopover: document.getElementById("share-popover"),
    sharePopoverTitle: document.getElementById("share-popover-title"),
    sharePreviewText: document.getElementById("share-preview-text"),
    closeShareBtn: document.getElementById("close-share-btn"),
    copySharePreviewBtn: document.getElementById("copy-share-preview-btn"),
    toggleNewRoomBtn: document.getElementById("toggle-new-room-btn"),
    newRoomPanel: document.getElementById("new-room-panel"),
    closeNewRoomBtn: document.getElementById("close-new-room-btn"),
    newRoomForm: document.getElementById("new-room-form"),
    newRoomOccasion: document.getElementById("new-room-occasion"),
    newRoomHostName: document.getElementById("new-room-host-name"),
    newRoomHostMode: document.getElementById("new-room-host-mode"),
    newRoomDate: document.getElementById("new-room-date"),
    newRoomTime: document.getElementById("new-room-time"),
    newRoomDecideLater: document.getElementById("new-room-decide-later"),
    createRoomSubmitBtn: document.getElementById("create-room-submit-btn"),
    newRoomError: document.getElementById("new-room-error"),
    roomWorkspace: document.getElementById("room-workspace"),
    heroPeopleCount: document.getElementById("hero-people-count"),
    heroRestaurantName: document.getElementById("hero-restaurant-name"),
    heroSubline: document.getElementById("hero-subline"),
    heroStatusPill: document.getElementById("hero-status-pill"),
    heroCountdownLabel: document.getElementById("hero-countdown-label"),
    heroCountdownValue: document.getElementById("hero-countdown-value"),
    heroMarginNote: document.getElementById("hero-margin-note"),
    editHeroBtn: document.getElementById("edit-hero-btn"),
    addNoteForm: document.getElementById("add-note-form"),
    roomNotesInput: document.getElementById("room-notes-input"),
    addNoteBtn: document.getElementById("add-note-btn"),
    notesGrid: document.getElementById("notes-grid"),
    notesStatus: document.getElementById("notes-status"),
    heroEditForm: document.getElementById("hero-edit-form"),
    editOccasion: document.getElementById("edit-occasion"),
    editVenueName: document.getElementById("edit-venue-name"),
    editEventDate: document.getElementById("edit-event-date"),
    editEventTime: document.getElementById("edit-event-time"),
    editGraceMins: document.getElementById("edit-grace-mins"),
    editParkingMins: document.getElementById("edit-parking-mins"),
    clearEventTimeBtn: document.getElementById("clear-event-time-btn"),
    cancelHeroEditBtn: document.getElementById("cancel-hero-edit-btn"),
    activeDelaysBar: document.getElementById("active-delays-bar"),
    activeDelaysChips: document.getElementById("active-delays-chips"),
    clearDelaysBtn: document.getElementById("clear-delays-btn"),
    participantsGrid: document.getElementById("participants-grid"),
    toggleJoinFormBtn: document.getElementById("toggle-join-form-btn"),
    closeJoinFormBtn: document.getElementById("close-join-form-btn"),
    joinForm: document.getElementById("join-form"),
    joinName: document.getElementById("join-name"),
    joinMode: document.getElementById("join-mode"),
    joinEarliest: document.getElementById("join-earliest"),
    joinMustLeave: document.getElementById("join-must-leave"),
    joinFeedback: document.getElementById("join-feedback"),
    lockToggleBtn: document.getElementById("lock-toggle-btn"),
    needsReviewBanner: document.getElementById("needs-review-banner"),
    reviewVenueName: document.getElementById("review-venue-name"),
    keepLockedBtn: document.getElementById("keep-locked-btn"),
    unlockRerankBtn: document.getElementById("unlock-rerank-btn"),
    hostPermissionNote: document.getElementById("host-permission-note"),
    addTimingForm: document.getElementById("add-timing-form"),
    customTimingInput: document.getElementById("custom-timing-input"),
    candidateTimingsGrid: document.getElementById("candidate-timings-grid"),
    tabBtnFairness: document.getElementById("tab-btn-fairness"),
    tabBtnSuggestions: document.getElementById("tab-btn-suggestions"),
    panelFairness: document.getElementById("panel-fairness"),
    panelSuggestions: document.getElementById("panel-suggestions"),
    centroidSummary: document.getElementById("centroid-summary"),
    fairnessTbody: document.getElementById("fairness-tbody"),
    suggestionsList: document.getElementById("suggestions-list"),
    toggleSuggestionFormBtn: document.getElementById("toggle-suggestion-form-btn"),
    closeSuggestionFormBtn: document.getElementById("close-suggestion-form-btn"),
    suggestionForm: document.getElementById("suggestion-form"),
    sugVenueName: document.getElementById("sug-venue-name"),
    sugTime: document.getElementById("sug-time"),
    sugBy: document.getElementById("sug-by"),
    sugNotes: document.getElementById("sug-notes"),
    sugFeedback: document.getElementById("sug-feedback"),
    timelineWindowBar: document.getElementById("timeline-window-bar"),
    timelineRows: document.getElementById("timeline-rows"),
    trafficForm: document.getElementById("traffic-form"),
    trafficAreaSelect: document.getElementById("traffic-area-select"),
    trafficDelaySlider: document.getElementById("traffic-delay-slider"),
    trafficDelayReadout: document.getElementById("traffic-delay-readout"),
    trafficNoteInput: document.getElementById("traffic-note-input"),
    reportTrafficBtn: document.getElementById("report-traffic-btn"),
    alertCountBadge: document.getElementById("alert-count-badge"),
    alertFeedList: document.getElementById("alert-feed-list"),
    sectionPeople: document.getElementById("section-people"),
    sectionVenue: document.getElementById("section-venue"),
    sectionTimeline: document.getElementById("section-timeline"),
    sectionTraffic: document.getElementById("section-traffic"),
    sectionNotes: document.getElementById("notes-card"),
    summaryPeople: document.getElementById("summary-people"),
    summaryVenue: document.getElementById("summary-venue"),
    summaryTimeline: document.getElementById("summary-timeline"),
    summaryTraffic: document.getElementById("summary-traffic"),
    summaryNotes: document.getElementById("summary-notes"),
  };

  function resolveApiBase() {
    if (window.TABLE_SYNC_API_BASE) {
      return String(window.TABLE_SYNC_API_BASE).replace(/\/$/, "");
    }
    var params = new URLSearchParams(window.location.search);
    var queryApi = params.get("api");
    if (queryApi) {
      return queryApi.replace(/\/$/, "");
    }
    if (window.location.protocol === "file:") {
      return "http://127.0.0.1:8000";
    }
    return "";
  }

  function getRequestedPlanId() {
    var params = new URLSearchParams(window.location.search);
    return params.get("plan") || "";
  }

  function getDefaultDateAndTime() {
    var d = new Date();
    var mins = d.getMinutes();
    var addMins = mins < 30 ? 30 - mins : 60 - mins;
    d.setMinutes(mins + addMins, 0, 0);
    var pad = function (n) {
      return String(n).padStart(2, "0");
    };
    return {
      date: d.getFullYear() + "-" + pad(d.getMonth() + 1) + "-" + pad(d.getDate()),
      time: pad(d.getHours()) + ":" + pad(d.getMinutes()),
    };
  }

  function applyDefaultNewRoomDateTime() {
    var defaults = getDefaultDateAndTime();
    if (elements.newRoomDate) elements.newRoomDate.value = defaults.date;
    if (elements.newRoomTime) elements.newRoomTime.value = defaults.time;
  }

  function combineDateAndTime(dateVal, timeVal) {
    var cleanedTime = String(timeVal || "").trim();
    if (!cleanedTime) {
      return "";
    }
    var cleanedDate = String(dateVal || "").trim() || getDefaultDateAndTime().date;
    return cleanedDate + "T" + cleanedTime;
  }

  function getSearchBiasCoords() {
    if (state.userLocation) {
      return state.userLocation;
    }
    var plan = state.activePlan;
    if (!plan) return null;
    if (plan.venue_location && plan.venue_location.lat != null && plan.venue_location.lng != null) {
      return { lat: plan.venue_location.lat, lng: plan.venue_location.lng };
    }
    if (
      plan.fairness &&
      plan.fairness.centroid &&
      plan.fairness.centroid.lat != null &&
      plan.fairness.centroid.lng != null
    ) {
      return { lat: plan.fairness.centroid.lat, lng: plan.fairness.centroid.lng };
    }
    var people = plan.participants || plan.cars || [];
    if (people.length > 0 && people[0].origin && people[0].origin.lat != null) {
      return { lat: people[0].origin.lat, lng: people[0].origin.lng };
    }
    return null;
  }

  function localBrowserIsoNow() {
    var d = new Date();
    var pad = function (n) {
      return String(n).padStart(2, "0");
    };
    return (
      d.getFullYear() +
      "-" +
      pad(d.getMonth() + 1) +
      "-" +
      pad(d.getDate()) +
      "T" +
      pad(d.getHours()) +
      ":" +
      pad(d.getMinutes())
    );
  }

  function updateLiveClockBadge() {
    var nowStr = new Date().toLocaleTimeString([], {
      hour: "numeric",
      minute: "2-digit",
    });
    elements.liveClockBadge.textContent = "Now: " + nowStr;
  }

  function loadStoredHostToken(planId) {
    if (!planId) return "";
    try {
      return window.localStorage.getItem(HOST_TOKEN_PREFIX + planId) || "";
    } catch (e) {
      return "";
    }
  }

  function saveHostToken(planId, token) {
    if (!planId) return;
    state.hostToken = token || "";
    try {
      if (token) {
        window.localStorage.setItem(HOST_TOKEN_PREFIX + planId, token);
      } else {
        window.localStorage.removeItem(HOST_TOKEN_PREFIX + planId);
      }
    } catch (e) {
      // Ignore storage errors
    }
  }

  function loadParticipantTokens(planId) {
    if (!planId) return {};
    try {
      var raw = window.localStorage.getItem(PARTICIPANT_TOKEN_PREFIX + planId);
      return raw ? JSON.parse(raw) : {};
    } catch (e) {
      return {};
    }
  }

  function saveParticipantToken(planId, participantId, token) {
    if (!planId || !participantId || !token) return;
    state.participantTokens[participantId] = token;
    try {
      window.localStorage.setItem(
        PARTICIPANT_TOKEN_PREFIX + planId,
        JSON.stringify(state.participantTokens)
      );
    } catch (e) {
      // Ignore storage errors
    }
  }

  function withCurrentTimeParam(path) {
    var sep = path.indexOf("?") >= 0 ? "&" : "?";
    return path + sep + "current_time=" + encodeURIComponent(localBrowserIsoNow());
  }

  async function apiRequest(path, options) {
    var fetchOptions = options ? Object.assign({}, options) : {};
    var headers = Object.assign({}, fetchOptions.headers || {});
    if (state.hostToken) {
      headers["X-Host-Token"] = state.hostToken;
    }
    if (fetchOptions.participantId && state.participantTokens[fetchOptions.participantId]) {
      headers["X-Participant-Token"] = state.participantTokens[fetchOptions.participantId];
    }
    delete fetchOptions.participantId;
    fetchOptions.headers = headers;

    var url = path.indexOf("/places/") === 0 ? API_BASE + path : API_BASE + withCurrentTimeParam(path);
    var response = await fetch(url, fetchOptions);
    var data = await response.json();
    if (!response.ok) {
      throw new Error(data.detail || data.error || "Request failed");
    }
    return data;
  }

  /* Reusable Debounced Global Place Search Widget with Auto-Geocode & Current Location */
  function createPlacePicker(inputEl, resultsEl, chipEl, statusEl, useLocBtn, initialLocation) {
    var selectedLocation = initialLocation || null;
    var debounceTimer = null;
    var activeRequestCounter = 0;

    function setStatus(message, isError) {
      if (!statusEl) return;
      if (!message) {
        statusEl.classList.add("hidden");
        statusEl.classList.remove("is-error");
        statusEl.textContent = "";
        return;
      }
      statusEl.classList.remove("hidden");
      statusEl.classList.toggle("is-error", Boolean(isError));
      statusEl.textContent = message;
    }

    function updateChip() {
      if (selectedLocation) {
        chipEl.classList.remove("hidden");
        chipEl.textContent = "Pinned: " + shortPlaceLabel(selectedLocation.label);
      } else {
        chipEl.classList.add("hidden");
        chipEl.textContent = "";
      }
    }

    function setLocation(loc) {
      selectedLocation = loc || null;
      inputEl.value = selectedLocation ? selectedLocation.label : "";
      resultsEl.classList.add("hidden");
      resultsEl.innerHTML = "";
      setStatus("", false);
      updateChip();
    }

    function renderResults(items) {
      resultsEl.innerHTML = "";
      if (!items || items.length === 0) {
        resultsEl.classList.add("hidden");
        setStatus("No matches found—try adding a city name", true);
        return;
      }

      setStatus("", false);
      items.forEach(function (item) {
        var btn = document.createElement("button");
        btn.type = "button";
        btn.className = "place-result-btn";
        btn.setAttribute("role", "option");

        var titleSpan = document.createElement("span");
        titleSpan.className = "place-result-title";
        titleSpan.textContent = item.title || item.label;

        btn.appendChild(titleSpan);

        if (item.subtitle) {
          var subtitleSpan = document.createElement("span");
          subtitleSpan.className = "place-result-subtitle";
          subtitleSpan.textContent = item.subtitle;
          btn.appendChild(subtitleSpan);
        }

        btn.addEventListener("click", function () {
          setLocation(item);
        });
        resultsEl.appendChild(btn);
      });
      resultsEl.classList.remove("hidden");
    }

    async function fetchPlaces(queryText) {
      var trimmed = queryText.trim();
      var path = "/places/search?q=" + encodeURIComponent(trimmed) + "&limit=5";
      var bias = getSearchBiasCoords();
      if (bias) {
        path +=
          "&lat=" +
          encodeURIComponent(Number(bias.lat).toFixed(6)) +
          "&lng=" +
          encodeURIComponent(Number(bias.lng).toFixed(6));
      }
      var data = await apiRequest(path);
      if (data.geo_provider_label) {
        state.geoProviderLabel = data.geo_provider_label;
        elements.geoProviderBadge.textContent = state.geoProviderLabel;
      }
      return data.results || [];
    }

    async function runSearch(queryText) {
      var trimmed = queryText.trim();
      if (trimmed.length < 2) {
        resultsEl.classList.add("hidden");
        setStatus("", false);
        return;
      }
      var reqId = ++activeRequestCounter;
      setStatus("Searching...", false);
      try {
        var items = await fetchPlaces(trimmed);
        if (reqId !== activeRequestCounter) return;
        renderResults(items);
      } catch (err) {
        if (reqId !== activeRequestCounter) return;
        resultsEl.classList.add("hidden");
        setStatus("Location lookup failed — check connection and retry.", true);
      }
    }

    async function resolveLocation() {
      if (selectedLocation) {
        return selectedLocation;
      }
      var typed = inputEl.value.trim();
      if (typed.length < 2) {
        setStatus("Please enter a neighbourhood, café, or address.", true);
        return null;
      }
      clearTimeout(debounceTimer);
      setStatus("Searching...", false);
      try {
        var items = await fetchPlaces(typed);
        if (items.length > 0) {
          setLocation(items[0]);
          return items[0];
        }
        setStatus("No matches found—try adding a city name", true);
        return null;
      } catch (err) {
        setStatus("Location lookup failed — check connection and retry.", true);
        return null;
      }
    }

    inputEl.addEventListener("input", function () {
      if (selectedLocation && inputEl.value.trim() !== selectedLocation.label) {
        selectedLocation = null;
        updateChip();
      }
      clearTimeout(debounceTimer);
      debounceTimer = setTimeout(function () {
        runSearch(inputEl.value);
      }, 280);
    });

    if (useLocBtn) {
      var defaultBtnLabel = useLocBtn.textContent;
      useLocBtn.addEventListener("click", function () {
        if (!navigator.geolocation) {
          setStatus("Geolocation is not supported in this browser.", true);
          return;
        }
        useLocBtn.disabled = true;
        useLocBtn.textContent = "…";
        setStatus("Detecting your current location...", false);
        navigator.geolocation.getCurrentPosition(
          async function (pos) {
            try {
              var lat = pos.coords.latitude;
              var lng = pos.coords.longitude;
              state.userLocation = { lat: lat, lng: lng };
              var data = await apiRequest(
                "/places/reverse?lat=" +
                  encodeURIComponent(lat) +
                  "&lng=" +
                  encodeURIComponent(lng)
              );
              if (data.geo_provider_label) {
                state.geoProviderLabel = data.geo_provider_label;
                elements.geoProviderBadge.textContent = state.geoProviderLabel;
              }
              if (data.result) {
                setLocation(data.result);
              } else {
                setStatus("Could not resolve your address — please type an area.", true);
              }
            } catch (err) {
              setStatus("Reverse geocoding failed — please search manually.", true);
            } finally {
              useLocBtn.disabled = false;
              useLocBtn.textContent = defaultBtnLabel;
            }
          },
          function (geoErr) {
            useLocBtn.disabled = false;
            useLocBtn.textContent = defaultBtnLabel;
            var msg =
              geoErr && geoErr.code === 1
                ? "Location permission denied — please search manually."
                : "Could not detect current location — please search manually.";
            setStatus(msg, true);
          },
          { enableHighAccuracy: true, timeout: 10000, maximumAge: 60000 }
        );
      });
    }

    document.addEventListener("click", function (event) {
      if (!inputEl.contains(event.target) && !resultsEl.contains(event.target)) {
        resultsEl.classList.add("hidden");
      }
    });

    updateChip();

    return {
      getLocation: function () {
        return selectedLocation;
      },
      resolveLocation: resolveLocation,
      hasTypedText: function () {
        return inputEl.value.trim().length > 0;
      },
      setLocation: setLocation,
      clear: function () {
        setLocation(null);
      },
    };
  }

  var pickers = {
    newRoomHost: createPlacePicker(
      document.getElementById("new-room-host-place-input"),
      document.getElementById("new-room-host-place-results"),
      document.getElementById("new-room-host-place-chip"),
      document.getElementById("new-room-host-place-status"),
      document.getElementById("new-room-use-location-btn")
    ),
    editVenue: createPlacePicker(
      document.getElementById("edit-venue-place-input"),
      document.getElementById("edit-venue-place-results"),
      document.getElementById("edit-venue-place-chip"),
      document.getElementById("edit-venue-place-status"),
      document.getElementById("edit-venue-use-location-btn")
    ),
    join: createPlacePicker(
      document.getElementById("join-place-input"),
      document.getElementById("join-place-results"),
      document.getElementById("join-place-chip"),
      document.getElementById("join-place-status"),
      document.getElementById("join-use-location-btn")
    ),
    suggestion: createPlacePicker(
      document.getElementById("sug-place-input"),
      document.getElementById("sug-place-results"),
      document.getElementById("sug-place-chip"),
      document.getElementById("sug-place-status"),
      document.getElementById("sug-use-location-btn")
    ),
  };

  function statusCssClass(status) {
    if (status === "MISSED_GRACE") return "missed-grace";
    if (status === "AT_RISK") return "at-risk";
    return "on-track";
  }

  function modeDisplayLabel(mode) {
    if (mode === "metro") return "Metro";
    if (mode === "bike") return "Bike";
    return "Car";
  }

  function formatDurationMins(totalMins) {
    var absMins = Math.abs(Math.round(Number(totalMins) || 0));
    if (absMins < 60) {
      return absMins + "m";
    }
    var hours = Math.floor(absMins / 60);
    var mins = absMins % 60;
    return mins > 0 ? hours + "h " + mins + "m" : hours + "h";
  }

  function formatSpotName(rawName) {
    var name = String(rawName || "").trim();
    if (!name || name === "Group Midpoint (Centroid)" || name === "Centroid") {
      return "";
    }
    return name;
  }

  function shortPlaceLabel(rawLabel) {
    var text = String(rawLabel || "").trim();
    if (!text) return "";
    if (text === "Group Midpoint (Centroid)" || text === "Centroid") {
      return "Midpoint";
    }
    var parts = text
      .split(",")
      .map(function (p) {
        return p.trim();
      })
      .filter(Boolean);
    if (parts.length <= 2) {
      return parts.join(", ");
    }
    return parts.slice(0, 2).join(", ");
  }

  function formatCompactClock(displayStr, minsFromNow) {
    var text = String(displayStr || "").trim();
    if (!text) return "";
    var commaIdx = text.indexOf(", ");
    if (commaIdx === -1) {
      return text;
    }
    if (typeof minsFromNow === "number" && !Number.isNaN(minsFromNow) && minsFromNow < 1440) {
      return text.slice(commaIdx + 2);
    }
    return text.slice(0, commaIdx) + " · " + text.slice(commaIdx + 2);
  }

  function formatCountdownMinutes(totalMins) {
    if (totalMins < 0) {
      return formatDurationMins(Math.abs(totalMins)) + " past";
    }
    return formatDurationMins(totalMins) + " left";
  }

  function formatAlertTimestamp(isoString) {
    if (!isoString) return "";
    var parsed = new Date(isoString);
    if (Number.isNaN(parsed.getTime())) return isoString;
    return parsed.toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" });
  }

  function formatAlertLocation(zone) {
    var cleaned = String(zone || "Room update")
      .replace(/,\s*Bengaluru,\s*Karnataka,\s*India$/i, "")
      .replace(/,\s*Karnataka,\s*India$/i, "")
      .replace(/,\s*India$/i, "")
      .trim();
    return shortPlaceLabel(cleaned) || "Room update";
  }

  function formatAlertStatusLabel(statusCode) {
    if (statusCode === "MISSED_GRACE") return "Past cutoff";
    if (statusCode === "AT_RISK") return "Meetup at risk";
    return "Meetup on track";
  }

  function buildAlertDisplayParts(alert) {
    var msg = String(alert.message || "").trim();
    var delayMins = Number(alert.delay_mins || 0);
    if (!delayMins) {
      var delayMatch = msg.match(/\+(\d+)\s*m\s+delay/i);
      if (delayMatch) {
        delayMins = Number(delayMatch[1]);
      }
    }

    if (!delayMins) {
      var cleanedMsg = msg
        .replace(/^\[[^\]]+\]\s*/g, "")
        .replace(/\b(ON_TRACK|AT_RISK|MISSED_GRACE)\b/g, function (m) {
          return formatAlertStatusLabel(m);
        })
        .replace(/\s*Updated \d+ road trip\(s\)\.?/gi, "")
        .trim();
      return {
        headline: cleanedMsg || "Delays cleared",
        impact: "",
        statusLine: "",
      };
    }

    var reasonMatch = msg.match(/—\s*"([^"]+)"/);
    var reason = reasonMatch ? reasonMatch[1].trim() : "Road delay";
    var headline = reason + " — +" + delayMins + "m delay";

    var bikeMins = Math.round(delayMins * 0.5);
    var impact = "Car +" + delayMins + "m · Bike +" + bikeMins + "m · Metro unaffected";

    var statusParts = [formatAlertStatusLabel(alert.overall_status)];
    var atRiskMatch = msg.match(/At risk:\s*([^.]+)\./i);
    if (atRiskMatch && atRiskMatch[1].trim()) {
      statusParts.push("At risk: " + atRiskMatch[1].trim());
    }
    var metroMatch = msg.match(/Metro\s*\(([^)]+)\)\s*unaffected/i);
    if (metroMatch && metroMatch[1].trim()) {
      statusParts.push("Metro (" + metroMatch[1].trim() + ") unaffected");
    }

    return {
      headline: headline,
      impact: impact,
      statusLine: statusParts.join(" · "),
    };
  }

  function renderTrafficAreaOptions() {
    var plan = state.activePlan;
    var currentVal = elements.trafficAreaSelect.value || "All road routes";
    var options = ["All road routes"];
    if (plan) {
      if (plan.venue_zone && options.indexOf(plan.venue_zone) === -1) {
        options.push(plan.venue_zone);
      }
      (plan.participants || []).forEach(function (p) {
        if (p.origin_zone && options.indexOf(p.origin_zone) === -1) {
          options.push(p.origin_zone);
        }
      });
    }
    elements.trafficAreaSelect.innerHTML = "";
    options.forEach(function (label) {
      var opt = document.createElement("option");
      opt.value = label;
      opt.textContent = label;
      if (label === currentVal) opt.selected = true;
      elements.trafficAreaSelect.appendChild(opt);
    });
  }

  function renderHeaderAndHero() {
    var plan = state.activePlan;
    elements.storageBadge.textContent = state.storageMode;
    elements.geoProviderBadge.textContent = state.geoProviderLabel;

    if (!plan) {
      elements.roomBadges.classList.add("hidden");
      elements.copyInviteBtn.classList.add("hidden");
      setSharePopoverOpen(false);
      elements.roomWorkspace.classList.add("hidden");
      elements.newRoomPanel.classList.remove("hidden");
      elements.closeNewRoomBtn.classList.add("hidden");
      return;
    }

    elements.roomBadges.classList.remove("hidden");
    elements.copyInviteBtn.classList.remove("hidden");
    elements.roomWorkspace.classList.remove("hidden");
    elements.closeNewRoomBtn.classList.remove("hidden");

    var isHost = Boolean(state.hostToken);
    elements.occasionBadge.textContent = plan.occasion || "Dinner";
    elements.roomIdBadge.textContent = "Room: " + plan.plan_id;
    elements.lockStatePill.textContent = plan.is_locked ? "Locked" : "Planning";
    elements.lockStatePill.className =
      "lock-pill " + (plan.is_locked ? "state-locked" : "state-planning");

    var people = plan.participants || plan.cars || [];
    elements.heroPeopleCount.textContent =
      people.length + (people.length === 1 ? " person synced" : " people synced");

    elements.heroRestaurantName.textContent = plan.venue_name
      ? formatSpotName(plan.venue_name)
      : "Venue not selected yet";

    if (!plan.venue_selected && !plan.time_selected) {
      elements.heroSubline.textContent =
        "Pick a spot and time in Step 2.";
    } else if (!plan.venue_selected) {
      elements.heroSubline.textContent =
        plan.reservation_time_display + " · Pick a venue in Step 2";
    } else if (!plan.time_selected) {
      elements.heroSubline.textContent =
        shortPlaceLabel(plan.venue_zone) + " · Pick a time in Step 2 (" + plan.grace_period_mins + "m grace)";
    } else {
      elements.heroSubline.textContent =
        plan.reservation_time_display +
        " · " +
        plan.grace_period_mins +
        "m grace · " +
        plan.parking_buffer_mins +
        "m parking";
    }

    var showStatusPill = Boolean(plan.venue_selected && plan.time_selected);
    elements.heroStatusPill.classList.toggle("hidden", !showStatusPill);
    if (showStatusPill) {
      elements.heroStatusPill.textContent = plan.overall_status;
      elements.heroStatusPill.className = "status-pill status-" + statusCssClass(plan.overall_status);
    }

    if (!plan.time_selected) {
      elements.heroCountdownLabel.textContent = "Event Window";
      elements.heroCountdownValue.textContent = "Timing TBD";
      elements.heroMarginNote.textContent = "Select a time slot in Step 2";
    } else {
      elements.heroCountdownLabel.textContent = "Grace Cutoff Window";
      elements.heroCountdownValue.textContent = formatCountdownMinutes(plan.minutes_to_grace_cutoff);
      if (!plan.venue_selected) {
        elements.heroMarginNote.textContent = "Pick a venue location to see bottleneck";
      } else {
        var margin = plan.min_grace_margin_mins;
        var marginLabel = formatDurationMins(margin);
        elements.heroMarginNote.textContent =
          margin >= 0
            ? "Tightest (" + plan.bottleneck_car + "): +" + marginLabel
            : "Tightest (" + plan.bottleneck_car + "): -" + marginLabel + " past";
      }
    }

    elements.editHeroBtn.classList.toggle("hidden", !isHost);
    if (!state.editingHero) {
      elements.heroEditForm.classList.add("hidden");
    }

    var delayEntries = Object.entries(plan.live_delays || {}).filter(function (entry) {
      return Number(entry[1]) > 0;
    });
    if (delayEntries.length > 0) {
      elements.activeDelaysBar.classList.remove("hidden");
      elements.activeDelaysChips.innerHTML = "";
      delayEntries.forEach(function (entry) {
        var note = plan.live_delay_notes && plan.live_delay_notes[entry[0]];
        var fullZone = String(entry[0] || "");
        var shortZone = fullZone.split(",")[0].trim() || fullZone;
        var noteSuffix = note ? " (" + note + ")" : "";
        var chip = document.createElement("span");
        chip.className = "delay-chip";
        chip.textContent = shortZone + " +" + entry[1] + "m" + noteSuffix;
        chip.title = fullZone + " +" + entry[1] + "m" + noteSuffix;
        elements.activeDelaysChips.appendChild(chip);
      });
    } else {
      elements.activeDelaysBar.classList.add("hidden");
      elements.activeDelaysChips.innerHTML = "";
    }
  }

  function renderStep1Participants() {
    var plan = state.activePlan;
    if (!plan) return;

    var people = plan.participants || plan.cars || [];
    var isHost = Boolean(state.hostToken);
    elements.participantsGrid.innerHTML = "";

    people.forEach(function (person) {
      var canModify = isHost || Boolean(state.participantTokens[person.id]);
      var isEditingThis = state.editingParticipantId === person.id;

      var card = document.createElement("article");
      card.className = "participant-card";

      var top = document.createElement("div");
      top.className = "participant-top";

      var nameRow = document.createElement("div");
      nameRow.className = "participant-name-row";

      var nameEl = document.createElement("span");
      nameEl.className = "participant-name";
      nameEl.textContent = person.name;
      nameRow.appendChild(nameEl);

      if (person.is_host) {
        var hostTag = document.createElement("span");
        hostTag.className = "host-tag";
        hostTag.textContent = "Host";
        nameRow.appendChild(hostTag);
      }
      top.appendChild(nameRow);

      if (canModify) {
        var actions = document.createElement("div");
        actions.className = "participant-card-actions";

        var editBtn = document.createElement("button");
        editBtn.type = "button";
        editBtn.className = "card-mini-btn";
        editBtn.textContent = isEditingThis ? "Close" : "Edit";
        editBtn.addEventListener("click", function () {
          state.editingParticipantId = isEditingThis ? null : person.id;
          renderStep1Participants();
        });
        actions.appendChild(editBtn);

        if (people.length > 1) {
          var removeBtn = document.createElement("button");
          removeBtn.type = "button";
          removeBtn.className = "card-mini-btn danger";
          removeBtn.textContent = "Remove";
          removeBtn.addEventListener("click", function () {
            removeParticipant(person.id);
          });
          actions.appendChild(removeBtn);
        }

        top.appendChild(actions);
      }

      card.appendChild(top);

      if (isEditingThis) {
        var editForm = document.createElement("form");
        editForm.className = "participant-inline-edit";

        var nameInput = document.createElement("input");
        nameInput.type = "text";
        nameInput.className = "input-control";
        nameInput.value = person.name;
        nameInput.required = true;
        nameInput.setAttribute("aria-label", "Nickname");

        var placeWrap = document.createElement("div");
        placeWrap.className = "place-search-wrap";
        var placeInputRow = document.createElement("div");
        placeInputRow.className = "place-input-row";
        var placeInput = document.createElement("input");
        placeInput.type = "text";
        placeInput.className = "input-control";
        placeInput.autocomplete = "off";
        placeInput.placeholder = "Search any neighbourhood, café, or address...";
        var placeUseLocBtn = document.createElement("button");
        placeUseLocBtn.type = "button";
        placeUseLocBtn.className = "secondary-btn compact use-location-btn";
        placeUseLocBtn.textContent = "📍";
        placeUseLocBtn.title = "Use Current Location";
        placeUseLocBtn.setAttribute("aria-label", "Use Current Location");
        placeInputRow.appendChild(placeInput);
        placeInputRow.appendChild(placeUseLocBtn);
        var placeResults = document.createElement("div");
        placeResults.className = "place-results hidden";
        var placeStatus = document.createElement("div");
        placeStatus.className = "place-status hidden";
        var placeChip = document.createElement("div");
        placeChip.className = "selected-place-chip hidden";
        placeWrap.appendChild(placeInputRow);
        placeWrap.appendChild(placeResults);
        placeWrap.appendChild(placeStatus);
        placeWrap.appendChild(placeChip);

        var inlinePicker = createPlacePicker(
          placeInput,
          placeResults,
          placeChip,
          placeStatus,
          placeUseLocBtn,
          person.origin
        );

        var modeSelect = document.createElement("select");
        modeSelect.className = "input-control";
        modeSelect.setAttribute("aria-label", "Transport mode");
        ["car", "bike", "metro"].forEach(function (m) {
          var opt = document.createElement("option");
          opt.value = m;
          opt.textContent = modeDisplayLabel(m);
          if (m === person.mode) opt.selected = true;
          modeSelect.appendChild(opt);
        });

        var earliestInput = document.createElement("input");
        earliestInput.type = "time";
        earliestInput.className = "input-control";
        earliestInput.value = person.earliest_leave || "";
        earliestInput.setAttribute("aria-label", "Leave after");

        var mustLeaveInput = document.createElement("input");
        mustLeaveInput.type = "time";
        mustLeaveInput.className = "input-control";
        mustLeaveInput.value = person.must_leave_by || "";
        mustLeaveInput.setAttribute("aria-label", "Exit by");

        var btnRow = document.createElement("div");
        btnRow.className = "participant-inline-actions";

        var saveBtn = document.createElement("button");
        saveBtn.type = "submit";
        saveBtn.className = "primary-btn compact-primary";
        saveBtn.textContent = "Save";

        var cancelBtn = document.createElement("button");
        cancelBtn.type = "button";
        cancelBtn.className = "secondary-btn compact";
        cancelBtn.textContent = "Cancel";
        cancelBtn.addEventListener("click", function () {
          state.editingParticipantId = null;
          renderStep1Participants();
        });

        btnRow.appendChild(saveBtn);
        btnRow.appendChild(cancelBtn);

        editForm.appendChild(nameInput);
        editForm.appendChild(placeWrap);
        editForm.appendChild(modeSelect);
        editForm.appendChild(earliestInput);
        editForm.appendChild(mustLeaveInput);
        editForm.appendChild(btnRow);

        editForm.addEventListener("submit", async function (e) {
          e.preventDefault();
          var chosenOrigin = await inlinePicker.resolveLocation();
          if (!chosenOrigin) {
            return;
          }
          await saveParticipantEdits(person.id, {
            name: nameInput.value.trim(),
            origin: chosenOrigin,
            mode: modeSelect.value,
            earliest_leave: earliestInput.value,
            must_leave_by: mustLeaveInput.value,
          });
        });

        card.appendChild(editForm);
      } else {
        var meta = document.createElement("div");
        meta.className = "participant-meta";

        var zoneEl = document.createElement("span");
        zoneEl.className = "car-origin-tag";
        zoneEl.textContent = shortPlaceLabel(person.origin_zone);
        meta.appendChild(zoneEl);

        var modeEl = document.createElement("span");
        modeEl.className = "mode-pill mode-" + (person.mode || "car");
        modeEl.textContent = modeDisplayLabel(person.mode);
        meta.appendChild(modeEl);

        card.appendChild(meta);

        if (person.earliest_leave_display || person.must_leave_by_display) {
          var chips = document.createElement("div");
          chips.className = "constraint-chips";
          if (person.earliest_leave_display) {
            var c1 = document.createElement("span");
            c1.className = "constraint-chip";
            c1.textContent = "Leave after " + person.earliest_leave_display;
            chips.appendChild(c1);
          }
          if (person.must_leave_by_display) {
            var c2 = document.createElement("span");
            c2.className = "constraint-chip";
            c2.textContent = "Exit by " + person.must_leave_by_display;
            chips.appendChild(c2);
          }
          card.appendChild(chips);
        }
      }

      elements.participantsGrid.appendChild(card);
    });
  }

  function renderStep2VenueAndTiming() {
    var plan = state.activePlan;
    if (!plan) return;

    var isHost = Boolean(state.hostToken);
    var isLocked = Boolean(plan.is_locked);

    if (isLocked && plan.needs_review) {
      elements.needsReviewBanner.classList.remove("hidden");
      elements.reviewVenueName.textContent =
        formatSpotName(plan.venue_name || plan.venue_zone) || "this venue";
      elements.keepLockedBtn.disabled = !isHost;
      elements.unlockRerankBtn.disabled = !isHost;
    } else {
      elements.needsReviewBanner.classList.add("hidden");
    }

    elements.lockToggleBtn.textContent = isLocked ? "Unlock to Change" : "Lock Venue & Time";
    elements.lockToggleBtn.disabled = !isHost;

    if (!isHost) {
      elements.hostPermissionNote.classList.remove("hidden");
      elements.hostPermissionNote.textContent =
        "Guest view — you can add/edit your own entry, suggest venues or time slots, edit room notes, and report traffic. Only the host browser can lock or edit the final venue.";
    } else {
      elements.hostPermissionNote.classList.add("hidden");
    }

    // Candidate Event Timings
    elements.candidateTimingsGrid.innerHTML = "";
    (plan.candidate_timings || []).forEach(function (slot) {
      var wrap = document.createElement("div");
      wrap.className = "timing-card-wrap" + (slot.is_selected ? " is-selected" : "");

      var btn = document.createElement("button");
      btn.type = "button";
      btn.className = "timing-option";
      btn.disabled = isLocked || !isHost;

      var top = document.createElement("div");
      top.className = "timing-top";

      var clock = document.createElement("span");
      clock.className = "timing-clock";
      clock.textContent = slot.time_display;
      top.appendChild(clock);

      var pill = document.createElement("span");
      pill.className = "conflict-pill " + (slot.has_conflicts ? "warn" : "ok");
      pill.textContent = slot.has_conflicts
        ? slot.conflict_count + " conflict" + (slot.conflict_count > 1 ? "s" : "")
        : "No conflicts";
      top.appendChild(pill);

      var detail = document.createElement("div");
      detail.className = "timing-detail";
      detail.textContent = slot.has_conflicts
        ? slot.conflicts[0].message
        : "Works for everyone's time constraints";

      btn.appendChild(top);
      btn.appendChild(detail);

      btn.addEventListener("click", function () {
        var existingDate = plan.event_datetime ? plan.event_datetime.split("T")[0] : "";
        var patch = existingDate
          ? { event_datetime: existingDate + "T" + slot.time_hhmm }
          : { reservation_time: slot.time_hhmm };
        updatePlanFields(patch);
      });

      wrap.appendChild(btn);

      if (!isLocked && (plan.candidate_timings || []).length > 1) {
        var removeBtn = document.createElement("button");
        removeBtn.type = "button";
        removeBtn.className = "remove-timing-btn";
        removeBtn.setAttribute("aria-label", "Remove " + slot.time_display);
        removeBtn.textContent = "×";
        removeBtn.addEventListener("click", function () {
          manageTimingSlot({ remove_time: slot.time_hhmm });
        });
        wrap.appendChild(removeBtn);
      }

      elements.candidateTimingsGrid.appendChild(wrap);
    });

    // Regional Fairness Rankings + Fallback Banner
    var fairness = plan.fairness || {};
    var rankings = fairness.rankings || [];
    if (fairness.is_fallback) {
      elements.centroidSummary.classList.remove("hidden");
      elements.centroidSummary.className = "centroid-summary is-fallback";
      var reasonText =
        fairness.fallback_reason ||
        "No live local regions or traffic routes available. Add a custom spot below.";
      elements.centroidSummary.textContent =
        rankings.length > 0
          ? "Estimated fallback: " + reasonText
          : "Fallback notice: " + reasonText;
    } else if (rankings.length > 0 && fairness.recommended_name) {
      elements.centroidSummary.classList.remove("hidden");
      elements.centroidSummary.className = "centroid-summary";
      var trafficLabel =
        fairness.traffic_source === "live_aws" ? " · Live traffic" : "";
      elements.centroidSummary.textContent =
        "Fairest region: " +
        formatSpotName(fairness.recommended_name) +
        trafficLabel;
    } else {
      elements.centroidSummary.className = "centroid-summary hidden";
      elements.centroidSummary.textContent = "";
    }

    elements.fairnessTbody.innerHTML = "";
    if (rankings.length === 0) {
      var emptyTr = document.createElement("tr");
      var emptyTd = document.createElement("td");
      emptyTd.colSpan = 6;
      emptyTd.className = "fairness-empty-cell";
      emptyTd.textContent =
        fairness.fallback_reason ||
        "No local regions available yet. Add a spot in Custom Suggestions.";
      emptyTr.appendChild(emptyTd);
      elements.fairnessTbody.appendChild(emptyTr);
    }
    rankings.forEach(function (row) {
      var tr = document.createElement("tr");
      if (row.is_recommended) {
        tr.className = "is-top-pick";
      }

      var rankTd = document.createElement("td");
      rankTd.setAttribute("data-label", "Rank");
      var rankPill = document.createElement("span");
      rankPill.className = "rank-pill" + (row.is_recommended ? " top" : "");
      rankPill.textContent = "#" + row.rank;
      rankTd.appendChild(rankPill);

      var spotTd = document.createElement("td");
      spotTd.setAttribute("data-label", "Candidate Spot");
      spotTd.className = "zone-name-cell";
      spotTd.textContent = formatSpotName(row.name) || row.name;
      if (row.is_recommended) {
        var badge = document.createElement("span");
        badge.className = "best-badge";
        badge.textContent = "Fairest";
        spotTd.appendChild(badge);
      } else if (row.is_fallback_estimate && row.rank === 1) {
        var fbBadge = document.createElement("span");
        fbBadge.className = "best-badge fallback-badge";
        fbBadge.textContent = "Est. #1 (Fallback)";
        spotTd.appendChild(fbBadge);
      }
      if (row.kind === "suggestion") {
        var customBadge = document.createElement("span");
        customBadge.className = "best-badge custom-spot-badge";
        customBadge.textContent = "Custom";
        spotTd.appendChild(customBadge);
      }

      var worstTd = document.createElement("td");
      worstTd.setAttribute("data-label", "Worst Travel");
      worstTd.className = "score-strong";
      worstTd.textContent = row.worst_case_travel_mins + " min";

      var avgTd = document.createElement("td");
      avgTd.setAttribute("data-label", "Avg Travel");
      avgTd.textContent = row.average_travel_mins + " min";

      var distTd = document.createElement("td");
      distTd.setAttribute("data-label", "Max Dist");
      distTd.textContent = row.max_distance_km + " km";

      var actionTd = document.createElement("td");
      actionTd.setAttribute("data-label", "Action");
      var btn = document.createElement("button");
      btn.type = "button";
      btn.className = "secondary-btn compact";
      var isCurrentlySelected =
        plan.venue_location &&
        Math.abs(Number(plan.venue_location.lat) - Number(row.location.lat)) < 0.0005 &&
        Math.abs(Number(plan.venue_location.lng) - Number(row.location.lng)) < 0.0005;

      if (isCurrentlySelected) {
        btn.textContent = isLocked ? "Locked Here" : "Selected";
        btn.disabled = true;
      } else if (isLocked || !isHost) {
        btn.textContent = isLocked ? "Locked" : "Host Only";
        btn.disabled = true;
      } else {
        btn.textContent = "Select Spot";
        btn.addEventListener("click", function () {
          updatePlanFields({
            venue_name: row.name,
            venue_location: row.location,
          });
        });
      }
      actionTd.appendChild(btn);

      tr.appendChild(rankTd);
      tr.appendChild(spotTd);
      tr.appendChild(worstTd);
      tr.appendChild(avgTd);
      tr.appendChild(distTd);
      tr.appendChild(actionTd);
      elements.fairnessTbody.appendChild(tr);
    });

    // Custom suggestions list
    elements.suggestionsList.innerHTML = "";
    var suggestions = plan.suggestions || [];
    if (suggestions.length === 0) {
      var emptyMsg = document.createElement("p");
      emptyMsg.className = "card-subtitle";
      emptyMsg.textContent = "No custom venue suggestions yet. Add one below.";
      elements.suggestionsList.appendChild(emptyMsg);
    } else {
      suggestions.forEach(function (sug) {
        var card = document.createElement("div");
        card.className = "suggestion-card";

        var title = document.createElement("div");
        title.className = "suggestion-title";
        title.textContent =
          sug.venue_name +
          (sug.location ? " · " + shortPlaceLabel(sug.location.label) : "");

        var meta = document.createElement("div");
        meta.className = "suggestion-meta";
        meta.textContent =
          (sug.proposed_time ? "Proposed " + sug.proposed_time + " · " : "") +
          "Suggested by " +
          (sug.suggested_by || "Guest") +
          (sug.notes ? " — " + sug.notes : "");

        var pickBtn = document.createElement("button");
        pickBtn.type = "button";
        pickBtn.className = "secondary-btn compact";
        if (plan.venue_name === sug.venue_name && plan.venue_selected) {
          pickBtn.textContent = "Selected Spot";
          pickBtn.disabled = true;
        } else if (isLocked || !isHost) {
          pickBtn.textContent = isLocked ? "Locked" : "Host Only";
          pickBtn.disabled = true;
        } else {
          pickBtn.textContent = "Select This Venue";
          pickBtn.addEventListener("click", function () {
            var patch = {
              venue_name: sug.venue_name,
              venue_location: sug.location,
            };
            if (sug.proposed_time) {
              patch.reservation_time = sug.proposed_time;
            }
            updatePlanFields(patch);
          });
        }

        card.appendChild(title);
        card.appendChild(meta);
        card.appendChild(pickBtn);
        elements.suggestionsList.appendChild(card);
      });
    }
  }

  function renderStep3Timeline() {
    var plan = state.activePlan;
    if (!plan) return;

    var people = plan.participants || plan.cars || [];
    elements.timelineWindowBar.innerHTML = "";

    var nowSpan = document.createElement("span");
    nowSpan.className = "window-pill";
    nowSpan.textContent = "Now " + plan.reference_time_display;
    elements.timelineWindowBar.appendChild(nowSpan);

    var tableSpan = document.createElement("span");
    tableSpan.className = "window-pill table-pill";
    tableSpan.textContent = plan.time_selected
      ? formatCompactClock(plan.reservation_time_display, plan.minutes_to_reservation)
      : "Time TBD";
    elements.timelineWindowBar.appendChild(tableSpan);

    var cutoffSpan = document.createElement("span");
    cutoffSpan.className = "window-pill cutoff-pill";
    cutoffSpan.textContent = plan.time_selected
      ? "Cutoff " + formatCompactClock(plan.grace_cutoff_display, plan.minutes_to_grace_cutoff)
      : "Grace " + plan.grace_period_mins + "m";
    elements.timelineWindowBar.appendChild(cutoffSpan);

    elements.timelineRows.innerHTML = "";

    if (!plan.venue_selected) {
      var promptDiv = document.createElement("div");
      promptDiv.className = "timeline-row";
      promptDiv.textContent =
        "Venue location not selected yet — pick a spot in Step 2 to see per-person Leave-Now bars and ETAs.";
      elements.timelineRows.appendChild(promptDiv);
      return;
    }

    var maxTrip = 0;
    people.forEach(function (person) {
      if (person.total_trip_mins > maxTrip) maxTrip = person.total_trip_mins;
    });

    var resWindow = plan.time_selected ? Math.max(10, plan.minutes_to_reservation) : Math.max(30, maxTrip + 10);
    var graceWindow = plan.time_selected
      ? Math.max(resWindow + 5, plan.minutes_to_grace_cutoff)
      : resWindow + 15;
    var axisMaxMins = Math.max(graceWindow + 15, maxTrip + 10);
    var resPct = Math.min(94, Math.max(8, (resWindow / axisMaxMins) * 100));
    var gracePct = Math.min(98, Math.max(resPct + 3, (graceWindow / axisMaxMins) * 100));

    people.forEach(function (person) {
      var isBottleneck = person.total_trip_mins === maxTrip;
      var statusCls = statusCssClass(person.status);

      var row = document.createElement("div");
      row.className = "timeline-row" + (isBottleneck ? " is-bottleneck" : "");

      var topRow = document.createElement("div");
      topRow.className = "timeline-row-top";

      var identity = document.createElement("div");
      identity.className = "car-identity";

      var nameEl = document.createElement("span");
      nameEl.className = "car-name";
      nameEl.textContent = person.name + " · " + modeDisplayLabel(person.mode);
      identity.appendChild(nameEl);

      var originEl = document.createElement("span");
      originEl.className = "car-origin-tag";
      originEl.textContent =
        shortPlaceLabel(person.origin_zone) +
        " → " +
        shortPlaceLabel(plan.venue_name || plan.venue_zone) +
        " · " +
        Number(person.distance_km).toFixed(1) +
        " km";
      identity.appendChild(originEl);

      if (isBottleneck && people.length > 1) {
        var bottleneckEl = document.createElement("span");
        bottleneckEl.className = "bottleneck-tag";
        bottleneckEl.textContent = "Longest";
        identity.appendChild(bottleneckEl);
      }

      var timingSummary = document.createElement("div");
      timingSummary.className = "car-timing-summary";

      var breakdownEl = document.createElement("span");
      breakdownEl.className = "car-breakdown";
      var festivePart = person.festive_penalty_mins > 0 ? " + " + person.festive_penalty_mins + "m buffer" : "";
      var spikePart = person.live_delay_mins > 0 ? " + " + person.live_delay_mins + "m delay" : "";
      var bufferLabel = person.mode === "metro" ? "m walk" : "m park";
      breakdownEl.textContent =
        formatDurationMins(person.base_drive_mins) +
        festivePart +
        spikePart +
        " + " +
        person.parking_buffer_mins +
        bufferLabel +
        " = " +
        formatDurationMins(person.total_trip_mins) +
        " · ETA " +
        formatCompactClock(person.estimated_arrival_display, person.total_trip_mins);
      timingSummary.appendChild(breakdownEl);

      var leaveBadge = document.createElement("span");
      leaveBadge.className = "leave-badge " + statusCls;
      if (!plan.time_selected) {
        leaveBadge.textContent = formatDurationMins(person.total_trip_mins) + " trip";
      } else if (person.status === "MISSED_GRACE") {
        leaveBadge.textContent =
          "Missed cutoff (" + formatDurationMins(Math.abs(person.grace_margin_mins)) + " late)";
      } else if (person.leave_in_mins <= 0) {
        leaveBadge.textContent =
          "LEAVE NOW · +" + formatDurationMins(person.grace_margin_mins);
      } else if (person.leave_in_mins > 120) {
        leaveBadge.textContent =
          "Leave " + formatCompactClock(person.leave_by_display, person.leave_in_mins);
      } else {
        leaveBadge.textContent =
          "Leave in " +
          formatDurationMins(person.leave_in_mins) +
          " (" +
          formatCompactClock(person.leave_by_display, person.leave_in_mins) +
          ")";
      }
      timingSummary.appendChild(leaveBadge);

      topRow.appendChild(identity);
      topRow.appendChild(timingSummary);
      row.appendChild(topRow);

      var barTrack = document.createElement("div");
      barTrack.className = "bar-track";

      var totalPct = Math.min(99, (person.total_trip_mins / axisMaxMins) * 100);
      var driveSharePct =
        person.total_trip_mins > 0 ? (person.total_drive_mins / person.total_trip_mins) * 100 : 100;
      var parkSharePct = 100 - driveSharePct;

      var segmentWrap = document.createElement("div");
      segmentWrap.className = "bar-segment-wrap";
      segmentWrap.style.width = totalPct + "%";

      var driveSeg = document.createElement("div");
      driveSeg.className = "bar-drive " + statusCls;
      driveSeg.style.width = driveSharePct + "%";
      segmentWrap.appendChild(driveSeg);

      var parkSeg = document.createElement("div");
      parkSeg.className = "bar-parking";
      parkSeg.style.width = parkSharePct + "%";
      segmentWrap.appendChild(parkSeg);

      barTrack.appendChild(segmentWrap);

      if (plan.time_selected) {
        var resMarker = document.createElement("div");
        resMarker.className = "cutoff-marker reservation";
        resMarker.style.left = resPct + "%";

        var graceMarker = document.createElement("div");
        graceMarker.className = "cutoff-marker grace";
        graceMarker.style.left = gracePct + "%";

        barTrack.appendChild(resMarker);
        barTrack.appendChild(graceMarker);
      }

      row.appendChild(barTrack);
      elements.timelineRows.appendChild(row);
    });
  }

  function renderAlerts() {
    elements.alertCountBadge.textContent =
      state.alerts.length + " event" + (state.alerts.length === 1 ? "" : "s");
    elements.alertFeedList.innerHTML = "";

    if (state.alerts.length === 0) {
      var emptyLi = document.createElement("li");
      emptyLi.className = "alert-item severity-INFO";
      emptyLi.textContent = "No delays reported.";
      elements.alertFeedList.appendChild(emptyLi);
      return;
    }

    state.alerts.forEach(function (alert) {
      var li = document.createElement("li");
      li.className = "alert-item severity-" + (alert.severity || "INFO");

      var metaRow = document.createElement("div");
      metaRow.className = "alert-meta-row";

      var sourceTag = document.createElement("span");
      sourceTag.className = "alert-source-tag";
      sourceTag.textContent = formatAlertLocation(alert.zone);

      var timeSpan = document.createElement("span");
      timeSpan.textContent = formatAlertTimestamp(alert.timestamp);

      metaRow.appendChild(sourceTag);
      metaRow.appendChild(timeSpan);

      var parts = buildAlertDisplayParts(alert);
      var bodyWrap = document.createElement("div");
      bodyWrap.className = "alert-body-lines";

      var headlineP = document.createElement("p");
      headlineP.className = "alert-headline";
      headlineP.textContent = parts.headline;
      bodyWrap.appendChild(headlineP);

      if (parts.impact) {
        var impactP = document.createElement("p");
        impactP.className = "alert-impact";
        impactP.textContent = parts.impact;
        bodyWrap.appendChild(impactP);
      }

      if (parts.statusLine) {
        var statusP = document.createElement("p");
        statusP.className = "alert-status-line";
        statusP.textContent = parts.statusLine;
        bodyWrap.appendChild(statusP);
      }

      li.appendChild(metaRow);
      li.appendChild(bodyWrap);
      elements.alertFeedList.appendChild(li);
    });
  }

  function resolveCurrentAuthorName() {
    var plan = state.activePlan;
    if (!plan) return "";
    var people = plan.participants || plan.cars || [];
    for (var i = people.length - 1; i >= 0; i--) {
      if (state.participantTokens[people[i].id]) {
        return people[i].name;
      }
    }
    if (state.hostToken) {
      for (var j = 0; j < people.length; j++) {
        if (people[j].is_host) return people[j].name;
      }
    }
    return "";
  }

  function formatNoteTimestamp(isoString) {
    if (!isoString) return "";
    var parsed = new Date(isoString);
    if (Number.isNaN(parsed.getTime())) return "";
    return parsed.toLocaleTimeString([], { hour: "numeric", minute: "2-digit" });
  }

  async function deleteRoomNote(noteId) {
    if (!state.activePlan || !noteId) return;
    try {
      var res = await apiRequest(
        "/plans/" + encodeURIComponent(state.activePlan.plan_id) + "/notes",
        {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ delete_note_id: noteId }),
        }
      );
      state.activePlan = res.plan;
      renderAll(true);
    } catch (err) {
      elements.notesStatus.classList.remove("hidden");
      elements.notesStatus.textContent = err.message;
    }
  }

  function renderNotes() {
    var plan = state.activePlan;
    if (!plan || !elements.notesGrid) return;
    var notes = Array.isArray(plan.notes) ? plan.notes : [];
    var tintClasses = ["postit-butter", "postit-sage", "postit-blush"];
    elements.notesGrid.innerHTML = "";

    if (notes.length === 0) {
      var emptyMsg = document.createElement("p");
      emptyMsg.className = "notes-empty";
      emptyMsg.textContent = "No notes yet.";
      elements.notesGrid.appendChild(emptyMsg);
      return;
    }

    notes.forEach(function (note, idx) {
      var card = document.createElement("article");
      card.className = "postit-card " + tintClasses[idx % tintClasses.length];

      var top = document.createElement("div");
      top.className = "postit-top";

      var meta = document.createElement("span");
      meta.className = "postit-meta";
      var timeLabel = formatNoteTimestamp(note.created_at);
      if (note.author && timeLabel) {
        meta.textContent = note.author + " · " + timeLabel;
      } else {
        meta.textContent = note.author || timeLabel || "Note";
      }

      var delBtn = document.createElement("button");
      delBtn.type = "button";
      delBtn.className = "postit-delete-btn";
      delBtn.setAttribute("aria-label", "Delete note");
      delBtn.title = "Delete note";
      delBtn.textContent = "×";
      delBtn.addEventListener("click", function () {
        deleteRoomNote(note.id);
      });

      top.appendChild(meta);
      top.appendChild(delBtn);

      var body = document.createElement("p");
      body.className = "postit-text";
      body.textContent = note.text;

      card.appendChild(top);
      card.appendChild(body);
      elements.notesGrid.appendChild(card);
    });
  }

  function getRoomInviteUrl(plan) {
    return (
      window.location.origin +
      window.location.pathname +
      "?plan=" +
      encodeURIComponent(plan.plan_id)
    );
  }

  function buildSharePreviewText(plan) {
    if (!plan) return "";
    var inviteUrl = getRoomInviteUrl(plan);
    var occasion = plan.occasion || "Meetup";

    if (!plan.is_locked) {
      var inviteLines = [occasion + " — Add your starting spot & ride"];
      var metaParts = [];
      if (plan.venue_selected) {
        metaParts.push(formatSpotName(plan.venue_name || plan.venue_zone));
      }
      if (plan.time_selected) {
        metaParts.push(formatCompactClock(plan.reservation_time_display, plan.minutes_to_reservation));
      }
      if (metaParts.length > 0) {
        inviteLines.push(metaParts.join(" · "));
      }
      inviteLines.push(inviteUrl);
      return inviteLines.join("\n");
    }

    var venueLabel = plan.venue_selected
      ? formatSpotName(plan.venue_name || plan.venue_zone)
      : "Venue TBD";
    var timeLabel = plan.time_selected
      ? formatCompactClock(plan.reservation_time_display, plan.minutes_to_reservation)
      : "Time TBD";

    var lockedLines = [occasion + " · " + venueLabel + " · " + timeLabel];

    var people = (plan.participants || plan.cars || []).slice();
    if (people.length > 0 && plan.venue_selected) {
      people.sort(function (a, b) {
        if (plan.time_selected) {
          return Number(a.leave_in_mins) - Number(b.leave_in_mins);
        }
        return Number(b.total_trip_mins) - Number(a.total_trip_mins);
      });
      var firstPerson = people[0];
      var whenText = plan.time_selected
        ? formatCompactClock(firstPerson.leave_by_display, firstPerson.leave_in_mins)
        : formatDurationMins(firstPerson.total_trip_mins) + " trip";
      lockedLines.push("First to leave: " + firstPerson.name + " (" + whenText + ")");
    }

    lockedLines.push(inviteUrl);
    return lockedLines.join("\n");
  }

  function renderSharePopover() {
    if (!elements.sharePopover) return;
    var plan = state.activePlan;
    if (!plan) {
      elements.sharePopover.classList.add("hidden");
      return;
    }
    if (elements.sharePopoverTitle) {
      elements.sharePopoverTitle.textContent = plan.is_locked ? "Final summary" : "Invite";
    }
    if (elements.sharePreviewText) {
      elements.sharePreviewText.textContent = buildSharePreviewText(plan);
    }
  }

  function setSharePopoverOpen(isOpen) {
    state.sharePopoverOpen = Boolean(isOpen && state.activePlan);
    if (elements.sharePopover) {
      elements.sharePopover.classList.toggle("hidden", !state.sharePopoverOpen);
    }
    if (elements.copyInviteBtn) {
      elements.copyInviteBtn.setAttribute("aria-expanded", String(state.sharePopoverOpen));
    }
    if (state.sharePopoverOpen) {
      renderSharePopover();
    }
  }

  function resetDefaultSectionsForPlan(plan) {
    var unlocked = plan ? !plan.is_locked : true;
    state.sectionOpen = {
      people: unlocked,
      venue: unlocked,
      timeline: true,
      traffic: false,
      notes: true,
    };
  }

  function getSectionElementsMap() {
    return {
      people: { card: elements.sectionPeople, summary: elements.summaryPeople },
      venue: { card: elements.sectionVenue, summary: elements.summaryVenue },
      timeline: { card: elements.sectionTimeline, summary: elements.summaryTimeline },
      traffic: { card: elements.sectionTraffic, summary: elements.summaryTraffic },
      notes: { card: elements.sectionNotes, summary: elements.summaryNotes },
    };
  }

  function updateSectionSummaries() {
    var plan = state.activePlan;
    if (!plan) return;
    var people = plan.participants || plan.cars || [];
    if (elements.summaryPeople) {
      elements.summaryPeople.textContent =
        people.length + (people.length === 1 ? " person" : " people");
    }

    if (elements.summaryVenue) {
      var venuePart = plan.venue_selected
        ? formatSpotName(plan.venue_name || plan.venue_zone)
        : "Venue TBD";
      var timePart = plan.time_selected
        ? formatCompactClock(plan.reservation_time_display, plan.minutes_to_reservation)
        : "Time TBD";
      elements.summaryVenue.textContent = venuePart + " · " + timePart;
    }

    if (elements.summaryTimeline) {
      if (!plan.venue_selected) {
        elements.summaryTimeline.textContent = "Pick a venue";
      } else if (!plan.time_selected) {
        elements.summaryTimeline.textContent = people.length + " ETAs";
      } else {
        var sorted = people.slice().sort(function (a, b) {
          return Number(a.leave_in_mins) - Number(b.leave_in_mins);
        });
        if (sorted.length > 0) {
          elements.summaryTimeline.textContent =
            sorted[0].leave_in_mins <= 0
              ? "Leave now"
              : "Leave " + formatCompactClock(sorted[0].leave_by_display, sorted[0].leave_in_mins);
        } else {
          elements.summaryTimeline.textContent = "";
        }
      }
    }

    if (elements.summaryTraffic) {
      var activeDelays = Object.entries(plan.live_delays || {}).filter(function (entry) {
        return Number(entry[1]) > 0;
      }).length;
      elements.summaryTraffic.textContent =
        activeDelays === 0
          ? "No delays"
          : activeDelays + (activeDelays === 1 ? " delay" : " delays");
    }

    if (elements.summaryNotes) {
      var notesCount = Array.isArray(plan.notes) ? plan.notes.length : 0;
      elements.summaryNotes.textContent =
        notesCount === 0
          ? "Empty"
          : notesCount + (notesCount === 1 ? " note" : " notes");
    }
  }

  function syncSectionCards() {
    var map = getSectionElementsMap();
    Object.keys(map).forEach(function (key) {
      var entry = map[key];
      if (!entry.card) return;
      var isOpen = Boolean(state.sectionOpen[key]);
      entry.card.classList.toggle("is-collapsed", !isOpen);
      var toggleBtn = entry.card.querySelector("[data-section-toggle]");
      if (toggleBtn) {
        toggleBtn.setAttribute("aria-expanded", String(isOpen));
        var chevron = toggleBtn.querySelector(".section-chevron");
        if (chevron) {
          chevron.textContent = isOpen ? "▾" : "▸";
        }
      }
    });
  }

  function setSectionOpen(sectionKey, isOpen) {
    var map = getSectionElementsMap();
    var entry = map[sectionKey];
    state.sectionOpen[sectionKey] = Boolean(isOpen);
    if (entry && entry.card) {
      entry.card.classList.add("is-animating");
      setTimeout(function () {
        entry.card.classList.remove("is-animating");
      }, 240);
    }
    syncSectionCards();
  }

  function syncCollapsibleForms() {
    if (elements.joinForm) {
      elements.joinForm.classList.toggle("hidden", !state.joinFormOpen);
    }
    if (elements.toggleJoinFormBtn) {
      elements.toggleJoinFormBtn.textContent = state.joinFormOpen ? "Close" : "+ Add Person";
    }
    if (elements.suggestionForm) {
      elements.suggestionForm.classList.toggle("hidden", !state.suggestionFormOpen);
    }
    if (elements.toggleSuggestionFormBtn) {
      elements.toggleSuggestionFormBtn.textContent = state.suggestionFormOpen ? "Close" : "+ Add Venue";
    }
  }

  function renderAll(forceRender) {
    var key = JSON.stringify({
      plan: state.activePlan,
      alerts: state.alerts,
      storage: state.storageMode,
      geo: state.geoProviderLabel,
      host: Boolean(state.hostToken),
      editP: state.editingParticipantId,
      editH: state.editingHero,
      joinOpen: state.joinFormOpen,
      sugOpen: state.suggestionFormOpen,
      sections: state.sectionOpen,
    });
    if (!forceRender && key === state.lastRenderKey) {
      return;
    }
    state.lastRenderKey = key;

    renderHeaderAndHero();
    if (state.activePlan) {
      renderTrafficAreaOptions();
      renderStep1Participants();
      renderStep2VenueAndTiming();
      renderStep3Timeline();
      renderAlerts();
      renderNotes();
      updateSectionSummaries();
      syncSectionCards();
      syncCollapsibleForms();
      if (state.sharePopoverOpen) {
        renderSharePopover();
      }
    }
  }

  async function refreshCurrentRoom(silent) {
    if (!state.activePlan) return;
    try {
      var planId = state.activePlan.plan_id;
      var results = await Promise.all([
        apiRequest("/plans/" + encodeURIComponent(planId)),
        apiRequest("/alerts?plan_id=" + encodeURIComponent(planId)),
      ]);
      state.activePlan = results[0].plan;
      state.storageMode = results[0].storage_mode || state.storageMode;
      state.geoProviderLabel = results[0].geo_provider_label || state.geoProviderLabel;
      state.alerts = results[1].alerts || [];
      renderAll(false);
    } catch (err) {
      if (!silent) {
        console.error("Failed to refresh room:", err);
      }
    }
  }

  async function updatePlanFields(fields) {
    if (!state.activePlan) return;
    try {
      var res = await apiRequest(
        "/plans/" + encodeURIComponent(state.activePlan.plan_id),
        {
          method: "PATCH",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify(fields),
        }
      );
      state.activePlan = res.plan;
      state.storageMode = res.storage_mode || state.storageMode;
      state.geoProviderLabel = res.geo_provider_label || state.geoProviderLabel;
      renderAll(true);
    } catch (err) {
      alert(err.message);
    }
  }

  async function saveParticipantEdits(participantId, fields) {
    if (!state.activePlan) return;
    try {
      var res = await apiRequest(
        "/plans/" +
          encodeURIComponent(state.activePlan.plan_id) +
          "/participants/" +
          encodeURIComponent(participantId),
        {
          method: "PATCH",
          headers: { "Content-Type": "application/json" },
          participantId: participantId,
          body: JSON.stringify(fields),
        }
      );
      state.editingParticipantId = null;
      state.activePlan = res.plan;
      renderAll(true);
    } catch (err) {
      alert(err.message);
    }
  }

  async function removeParticipant(participantId) {
    if (!state.activePlan) return;
    try {
      var res = await apiRequest(
        "/plans/" +
          encodeURIComponent(state.activePlan.plan_id) +
          "/participants/" +
          encodeURIComponent(participantId),
        {
          method: "DELETE",
          participantId: participantId,
        }
      );
      if (state.editingParticipantId === participantId) {
        state.editingParticipantId = null;
      }
      state.activePlan = res.plan;
      renderAll(true);
    } catch (err) {
      alert(err.message);
    }
  }

  async function manageTimingSlot(payload) {
    if (!state.activePlan) return;
    try {
      var res = await apiRequest(
        "/plans/" + encodeURIComponent(state.activePlan.plan_id) + "/timings",
        {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify(payload),
        }
      );
      state.activePlan = res.plan;
      renderAll(true);
    } catch (err) {
      alert(err.message);
    }
  }

  async function toggleLockState(options) {
    if (!state.activePlan) return;
    try {
      var res = await apiRequest(
        "/plans/" + encodeURIComponent(state.activePlan.plan_id) + "/lock",
        {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify(options),
        }
      );
      state.activePlan = res.plan;
      renderAll(true);
    } catch (err) {
      alert(err.message);
    }
  }

  function startAutoPolling() {
    if (state.pollTimerId) {
      clearInterval(state.pollTimerId);
    }
    state.pollTimerId = setInterval(function () {
      if (document.hidden || !state.activePlan) return;
      if (state.editingHero || state.editingParticipantId) return;
      refreshCurrentRoom(true);
    }, POLL_INTERVAL_MS);
  }

  async function loadInitialState() {
    updateLiveClockBadge();
    setInterval(updateLiveClockBadge, 15000);

    try {
      var requestedId = getRequestedPlanId();
      var planData = requestedId
        ? await apiRequest("/plans/" + encodeURIComponent(requestedId))
        : await apiRequest("/plans");

      state.storageMode = planData.storage_mode || state.storageMode;
      state.geoProviderLabel = planData.geo_provider_label || state.geoProviderLabel;

      if (planData.plan) {
        state.activePlan = planData.plan;
      } else if (Array.isArray(planData.plans) && planData.plans.length > 0) {
        state.activePlan = planData.plans[0];
        window.history.replaceState(
          {},
          "",
          "?plan=" + encodeURIComponent(state.activePlan.plan_id)
        );
      }

      if (state.activePlan) {
        state.hostToken = loadStoredHostToken(state.activePlan.plan_id);
        state.participantTokens = loadParticipantTokens(state.activePlan.plan_id);
        var isUnjoinedInviteGuest =
          Boolean(requestedId) &&
          !state.hostToken &&
          Object.keys(state.participantTokens).length === 0;
        resetDefaultSectionsForPlan(state.activePlan);
        if (isUnjoinedInviteGuest) {
          state.sectionOpen.people = true;
        }
        state.joinFormOpen = isUnjoinedInviteGuest;
        state.suggestionFormOpen = false;
        var alertRes = await apiRequest(
          "/alerts?plan_id=" + encodeURIComponent(state.activePlan.plan_id)
        );
        state.alerts = alertRes.alerts || [];
      }

      renderAll(true);
      startAutoPolling();
    } catch (err) {
      console.error("Failed to load initial state:", err);
      renderAll(true);
    }
  }

  function switchTab(tabName) {
    state.activeTab = tabName;
    var isFairness = tabName === "fairness";
    elements.tabBtnFairness.classList.toggle("is-active", isFairness);
    elements.tabBtnFairness.setAttribute("aria-selected", String(isFairness));
    elements.tabBtnSuggestions.classList.toggle("is-active", !isFairness);
    elements.tabBtnSuggestions.setAttribute("aria-selected", String(!isFairness));
    elements.panelFairness.classList.toggle("hidden", !isFairness);
    elements.panelSuggestions.classList.toggle("hidden", isFairness);
  }

  function bindEvents() {
    applyDefaultNewRoomDateTime();

    elements.newRoomDate.addEventListener("input", function () {
      if (elements.newRoomDate.value) {
        elements.newRoomDecideLater.checked = false;
      }
    });

    elements.newRoomTime.addEventListener("input", function () {
      if (elements.newRoomTime.value) {
        elements.newRoomDecideLater.checked = false;
      }
    });

    elements.newRoomDecideLater.addEventListener("change", function () {
      if (!elements.newRoomDecideLater.checked) {
        if (!elements.newRoomDate.value || !elements.newRoomTime.value) {
          applyDefaultNewRoomDateTime();
        }
      }
    });

    document.querySelectorAll("[data-section-toggle]").forEach(function (btn) {
      btn.addEventListener("click", function () {
        var sectionKey = btn.getAttribute("data-section-toggle");
        if (!sectionKey) return;
        setSectionOpen(sectionKey, !state.sectionOpen[sectionKey]);
      });
    });

    elements.copyInviteBtn.addEventListener("click", function (event) {
      event.stopPropagation();
      if (!state.activePlan) return;
      setSharePopoverOpen(!state.sharePopoverOpen);
    });

    if (elements.closeShareBtn) {
      elements.closeShareBtn.addEventListener("click", function () {
        setSharePopoverOpen(false);
      });
    }

    if (elements.copySharePreviewBtn) {
      elements.copySharePreviewBtn.addEventListener("click", async function () {
        if (!state.activePlan) return;
        var text = buildSharePreviewText(state.activePlan);
        try {
          await navigator.clipboard.writeText(text);
          elements.copySharePreviewBtn.textContent = "Copied!";
          setTimeout(function () {
            elements.copySharePreviewBtn.textContent = "Copy";
          }, 2000);
        } catch (e) {
          window.prompt("Copy invite / summary:", text);
        }
      });
    }

    document.addEventListener("click", function (event) {
      if (!state.sharePopoverOpen || !elements.sharePopover) return;
      if (
        !elements.sharePopover.contains(event.target) &&
        !elements.copyInviteBtn.contains(event.target)
      ) {
        setSharePopoverOpen(false);
      }
    });

    document.addEventListener("keydown", function (event) {
      if (event.key === "Escape" && state.sharePopoverOpen) {
        setSharePopoverOpen(false);
      }
    });

    elements.addNoteForm.addEventListener("submit", async function (event) {
      event.preventDefault();
      if (!state.activePlan) return;
      var noteText = elements.roomNotesInput.value.trim();
      if (!noteText) return;
      elements.addNoteBtn.disabled = true;
      elements.notesStatus.classList.add("hidden");
      try {
        var res = await apiRequest(
          "/plans/" + encodeURIComponent(state.activePlan.plan_id) + "/notes",
          {
            method: "POST",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify({
              text: noteText,
              author: resolveCurrentAuthorName(),
            }),
          }
        );
        state.activePlan = res.plan;
        elements.roomNotesInput.value = "";
        renderAll(true);
      } catch (err) {
        elements.notesStatus.classList.remove("hidden");
        elements.notesStatus.textContent = err.message;
      } finally {
        elements.addNoteBtn.disabled = false;
      }
    });

    elements.toggleNewRoomBtn.addEventListener("click", function () {
      elements.newRoomPanel.classList.toggle("hidden");
    });

    elements.closeNewRoomBtn.addEventListener("click", function () {
      elements.newRoomPanel.classList.add("hidden");
    });

    elements.newRoomForm.addEventListener("submit", async function (event) {
      event.preventDefault();
      elements.newRoomError.classList.add("hidden");
      elements.createRoomSubmitBtn.disabled = true;
      try {
        var hostOrigin = await pickers.newRoomHost.resolveLocation();
        if (!hostOrigin) {
          elements.newRoomError.classList.remove("hidden");
          elements.newRoomError.textContent =
            "No matches found—try adding a city name (e.g. 'Uttarahalli, Bengaluru').";
          return;
        }
        var dtVal = elements.newRoomDecideLater.checked
          ? ""
          : combineDateAndTime(elements.newRoomDate.value, elements.newRoomTime.value);
        var res = await apiRequest("/plans", {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({
            create_new: true,
            occasion: elements.newRoomOccasion.value.trim(),
            host_name: elements.newRoomHostName.value.trim(),
            host_origin: hostOrigin,
            host_mode: elements.newRoomHostMode.value,
            event_datetime: dtVal,
          }),
        });

        state.activePlan = res.plan;
        state.alerts = [];
        state.editingHero = false;
        state.editingParticipantId = null;
        resetDefaultSectionsForPlan(res.plan);
        state.joinFormOpen = false;
        state.suggestionFormOpen = false;
        setSharePopoverOpen(false);

        if (res.host_token) {
          saveHostToken(res.plan.plan_id, res.host_token);
        }
        if (res.host_participant_id && res.host_participant_token) {
          state.participantTokens = {};
          saveParticipantToken(
            res.plan.plan_id,
            res.host_participant_id,
            res.host_participant_token
          );
        }

        window.history.replaceState(
          {},
          "",
          "?plan=" + encodeURIComponent(res.plan.plan_id)
        );
        elements.newRoomPanel.classList.add("hidden");
        elements.newRoomOccasion.value = "";
        elements.newRoomHostName.value = "";
        applyDefaultNewRoomDateTime();
        elements.newRoomDecideLater.checked = true;
        pickers.newRoomHost.clear();

        renderAll(true);
        startAutoPolling();
      } catch (err) {
        elements.newRoomError.classList.remove("hidden");
        elements.newRoomError.textContent = err.message;
      } finally {
        elements.createRoomSubmitBtn.disabled = false;
      }
    });

    elements.editHeroBtn.addEventListener("click", function () {
      if (!state.activePlan) return;
      state.editingHero = !state.editingHero;
      if (state.editingHero) {
        var defaults = getDefaultDateAndTime();
        elements.editOccasion.value = state.activePlan.occasion || "";
        elements.editVenueName.value = state.activePlan.venue_name || "";
        pickers.editVenue.setLocation(state.activePlan.venue_location || null);
        if (state.activePlan.event_datetime && state.activePlan.event_datetime.indexOf("T") !== -1) {
          var dtParts = state.activePlan.event_datetime.split("T");
          elements.editEventDate.value = dtParts[0] || defaults.date;
          elements.editEventTime.value = (dtParts[1] || "").slice(0, 5);
        } else if (state.activePlan.reservation_time) {
          elements.editEventDate.value = defaults.date;
          elements.editEventTime.value = state.activePlan.reservation_time;
        } else {
          elements.editEventDate.value = defaults.date;
          elements.editEventTime.value = defaults.time;
        }
        elements.editGraceMins.value = state.activePlan.grace_period_mins;
        elements.editParkingMins.value = state.activePlan.parking_buffer_mins;
        elements.heroEditForm.classList.remove("hidden");
      } else {
        elements.heroEditForm.classList.add("hidden");
      }
    });

    elements.cancelHeroEditBtn.addEventListener("click", function () {
      state.editingHero = false;
      elements.heroEditForm.classList.add("hidden");
    });

    elements.clearEventTimeBtn.addEventListener("click", function () {
      elements.editEventDate.value = "";
      elements.editEventTime.value = "";
    });

    elements.heroEditForm.addEventListener("submit", async function (event) {
      event.preventDefault();
      var resolvedVenueLoc = pickers.editVenue.hasTypedText()
        ? await pickers.editVenue.resolveLocation()
        : null;
      if (pickers.editVenue.hasTypedText() && !resolvedVenueLoc) {
        return;
      }
      state.editingHero = false;
      elements.heroEditForm.classList.add("hidden");
      await updatePlanFields({
        occasion: elements.editOccasion.value.trim(),
        venue_name: elements.editVenueName.value.trim(),
        venue_location: resolvedVenueLoc,
        event_datetime: combineDateAndTime(
          elements.editEventDate.value,
          elements.editEventTime.value
        ),
        grace_period_mins: Number(elements.editGraceMins.value || 15),
        parking_buffer_mins: Number(elements.editParkingMins.value || 10),
      });
    });

    elements.toggleJoinFormBtn.addEventListener("click", function () {
      state.joinFormOpen = !state.joinFormOpen;
      if (state.joinFormOpen && !state.sectionOpen.people) {
        setSectionOpen("people", true);
      }
      syncCollapsibleForms();
      if (state.joinFormOpen && elements.joinName) {
        elements.joinName.focus();
      }
    });

    elements.closeJoinFormBtn.addEventListener("click", function () {
      state.joinFormOpen = false;
      syncCollapsibleForms();
    });

    elements.toggleSuggestionFormBtn.addEventListener("click", function () {
      state.suggestionFormOpen = !state.suggestionFormOpen;
      syncCollapsibleForms();
      if (state.suggestionFormOpen && elements.sugVenueName) {
        elements.sugVenueName.focus();
      }
    });

    elements.closeSuggestionFormBtn.addEventListener("click", function () {
      state.suggestionFormOpen = false;
      syncCollapsibleForms();
    });

    elements.joinForm.addEventListener("submit", async function (event) {
      event.preventDefault();
      if (!state.activePlan) return;
      elements.joinFeedback.classList.add("hidden");
      try {
        var origin = await pickers.join.resolveLocation();
        if (!origin) {
          elements.joinFeedback.classList.remove("hidden");
          elements.joinFeedback.textContent =
            "No matches found—try adding a city name.";
          return;
        }
        var res = await apiRequest(
          "/plans/" + encodeURIComponent(state.activePlan.plan_id) + "/participants",
          {
            method: "POST",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify({
              name: elements.joinName.value.trim(),
              origin: origin,
              mode: elements.joinMode.value,
              earliest_leave: elements.joinEarliest.value,
              must_leave_by: elements.joinMustLeave.value,
            }),
          }
        );
        if (res.participant && res.participant_token) {
          saveParticipantToken(
            state.activePlan.plan_id,
            res.participant.id,
            res.participant_token
          );
        }
        state.activePlan = res.plan;
        state.joinFormOpen = false;
        elements.joinForm.reset();
        pickers.join.clear();
        elements.joinFeedback.classList.remove("hidden");
        elements.joinFeedback.textContent = res.needs_review
          ? res.participant.name + " joined — venue remains locked pending host review."
          : res.participant.name + " joined and Leave-Now windows updated.";
        renderAll(true);
      } catch (err) {
        elements.joinFeedback.classList.remove("hidden");
        elements.joinFeedback.textContent = err.message;
      }
    });

    elements.lockToggleBtn.addEventListener("click", function () {
      if (!state.activePlan) return;
      toggleLockState({ is_locked: !state.activePlan.is_locked });
    });

    elements.keepLockedBtn.addEventListener("click", function () {
      toggleLockState({ acknowledge_review: true });
    });

    elements.unlockRerankBtn.addEventListener("click", function () {
      toggleLockState({ is_locked: false });
    });

    elements.addTimingForm.addEventListener("submit", async function (event) {
      event.preventDefault();
      if (!elements.customTimingInput.value) return;
      await manageTimingSlot({ add_time: elements.customTimingInput.value });
      elements.customTimingInput.value = "";
    });

    elements.tabBtnFairness.addEventListener("click", function () {
      switchTab("fairness");
    });

    elements.tabBtnSuggestions.addEventListener("click", function () {
      switchTab("suggestions");
    });

    elements.suggestionForm.addEventListener("submit", async function (event) {
      event.preventDefault();
      if (!state.activePlan) return;
      elements.sugFeedback.classList.add("hidden");
      try {
        var loc = await pickers.suggestion.resolveLocation();
        if (!loc) {
          elements.sugFeedback.classList.remove("hidden");
          elements.sugFeedback.textContent =
            "No matches found—try adding a city name.";
          return;
        }
        var res = await apiRequest(
          "/plans/" + encodeURIComponent(state.activePlan.plan_id) + "/suggestions",
          {
            method: "POST",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify({
              venue_name: elements.sugVenueName.value.trim(),
              location: loc,
              proposed_time: elements.sugTime.value,
              suggested_by: elements.sugBy.value.trim() || "Guest",
              notes: elements.sugNotes.value.trim(),
            }),
          }
        );
        state.activePlan = res.plan;
        state.suggestionFormOpen = false;
        elements.suggestionForm.reset();
        pickers.suggestion.clear();
        renderAll(true);
      } catch (err) {
        elements.sugFeedback.classList.remove("hidden");
        elements.sugFeedback.textContent = err.message;
      }
    });

    elements.trafficDelaySlider.addEventListener("input", function (event) {
      elements.trafficDelayReadout.textContent = "+" + event.target.value + " mins";
    });

    elements.clearDelaysBtn.addEventListener("click", async function () {
      if (!state.activePlan) return;
      try {
        var res = await apiRequest("/reset-delays", {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ plan_id: state.activePlan.plan_id }),
        });
        if (res.plan) {
          state.activePlan = res.plan;
        }
        state.alerts = (res.alerts || []).filter(function (a) {
          return a.plan_id === state.activePlan.plan_id;
        });
        renderAll(true);
      } catch (err) {
        console.error(err);
      }
    });

    elements.trafficForm.addEventListener("submit", async function (event) {
      event.preventDefault();
      if (!state.activePlan) return;
      elements.reportTrafficBtn.disabled = true;
      try {
        var res = await apiRequest(
          "/plans/" + encodeURIComponent(state.activePlan.plan_id) + "/traffic",
          {
            method: "POST",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify({
              zone: elements.trafficAreaSelect.value,
              delay_mins: Number(elements.trafficDelaySlider.value),
              note: elements.trafficNoteInput.value.trim(),
            }),
          }
        );
        state.activePlan = res.plan;
        state.alerts = (res.alerts || []).filter(function (a) {
          return a.plan_id === state.activePlan.plan_id;
        });
        elements.trafficNoteInput.value = "";
        renderAll(true);
      } catch (err) {
        alert(err.message);
      } finally {
        elements.reportTrafficBtn.disabled = false;
      }
    });
  }

  bindEvents();
  loadInitialState();
})();
