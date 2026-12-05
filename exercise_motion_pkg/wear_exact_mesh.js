    // Runtime cursor and polynomial order match material_phase_playback.py.
    function sampleSerializedMaterialPhase(track, cursor, cyclic, count, width) {
      const intervals = cyclic ? count : count - 1;
      if (![1, 2].includes(track?.version) || track.cyclic !== cyclic || !Number.isFinite(cursor)
          || intervals < 1 || track.coefficients?.length !== intervals) {
        throw new Error("Invalid material phase track");
      }
      if (cyclic) cursor = ((cursor % count) + count) % count;
      else if (cursor < 0 || cursor > intervals) throw new Error("Outside nonloop phase clock");
      const index = Math.min(Math.floor(cursor), intervals - 1);
      const u = cursor - index;
      const rows = track.coefficients[index];
      if (!Array.isArray(rows) || rows.length !== 4
          || !rows.every(row => Array.isArray(row) && row.length === width
              && row.every(Number.isFinite))) throw new Error("Invalid material phase coefficients");
      const [a, b, c, d] = rows;
      const values = d.map((value, i) => ((a[i] * u + b[i]) * u + c[i]) * u + value);
      if (!values.every(Number.isFinite)) throw new Error("Nonfinite material phase sample");
      for (let i = 3; i < width; i += 4) {
        const norm = Math.hypot(...values.slice(i, i + 4));
        if (!Number.isFinite(norm) || norm < 1e-8) throw new Error("Degenerate material phase rotation");
        for (let j = i; j < i + 4; j++) values[j] /= norm;
      }
      if (track.version === 2) {
        const slots = (width - 3) / 4;
        const delta = track.rotationDelta?.[index];
        const topology = track.rotationTopology;
        if (track.rotationDelta?.length !== intervals || delta?.length !== 4
            || !delta.every(row => Array.isArray(row) && row.length === slots
              && row.every(v => Array.isArray(v) && v.length === 3 && v.every(Number.isFinite)))
            || !Array.isArray(topology) || topology.length !== slots) {
          throw new Error("Invalid compact phase rotations");
        }
        const multiply = ([x, y, z, w], [a, b, c, d]) => [
          w*a+x*d+y*c-z*b, w*b-x*c+y*d+z*a, w*c+x*b-y*a+z*d, w*d-x*a-y*b-z*c,
        ];
        const world = new Map();
        const baseWorld = new Map();
        for (const [slot, parent] of topology) {
          if (!Number.isInteger(slot) || slot < 0 || slot >= slots || world.has(slot)
              || (parent !== -1 && !world.has(parent))) {
            throw new Error("Invalid compact phase rotation topology");
          }
          const v = delta[3][slot].map((d, j) =>
            ((delta[0][slot][j]*u+delta[1][slot][j])*u+delta[2][slot][j])*u+d);
          const angle = Math.hypot(...v);
          if (!Number.isFinite(angle)) throw new Error("Nonfinite compact phase rotations");
          const scale = angle === 0 ? 0.5 : Math.sin(angle/2)/angle;
          const offset = 3 + 4*slot;
          const residual = values.slice(offset, offset+4);
          const base = parent === -1 ? residual : multiply(baseWorld.get(parent), residual);
          baseWorld.set(slot, base);
          const q = multiply([...v.map(x => x*scale), Math.cos(angle/2)], base);
          world.set(slot, q);
          const local = parent === -1 ? q : multiply(
            world.get(parent).map((x, j) => j === 3 ? x : -x), q);
          values.splice(offset, 4, ...local);
        }
      }
      return values;
    }

    function validateSerializedObjectPhase(object, cyclic, count) {
      const track = object.materialPhaseTrack;
      const vector = (v, size) => Array.isArray(v) && v.length === size
        && v.every(x => Number.isFinite(x) && Number.isFinite(Math.fround(x)));
      const intervals = cyclic ? count : count - 1;
      if (![1, 2].includes(track?.version) || typeof cyclic !== "boolean" || track.cyclic !== cyclic
          || (track.version === 1
            ? Object.hasOwn(track, "rotationDelta") || Object.hasOwn(track, "rotationTopology")
            : JSON.stringify(track.rotationTopology) !== "[[0,-1]]"
              || !Array.isArray(track.rotationDelta) || track.rotationDelta.length !== intervals)
          || object.geometryProvenance !== "inferred"
          || typeof object.inferenceBasis !== "string" || !object.inferenceBasis.trim()
          || !Array.isArray(object.poses) || object.poses.length !== count
          || !Array.isArray(track.coefficients) || track.coefficients.length !== intervals
          || count < 2)
        throw new Error("Unsupported rigid object phase");
      const keys = object.poses.map(({ translation, quaternionXYZW }) => {
        if (!vector(translation, 3) || !vector(quaternionXYZW, 4)
            || Math.abs(Math.hypot(...quaternionXYZW) - 1) > 1e-6)
          throw new Error("Invalid rigid object pose key");
        return [...translation, ...quaternionXYZW];
      });
      for (let i = 0; i < intervals; i++) {
        const rows = track.coefficients[i];
        const bounded = (row, size) => vector(row, size)
          && row.every(x => Math.abs(x) <= 3.4028234663852886e38 / 16);
        const delta = track.rotationDelta?.[i];
        if (!Array.isArray(rows) || rows.length !== 4 || !rows.every(row => bounded(row, 7))
            || track.version === 2 && (!Array.isArray(delta) || delta.length !== 4
              || !delta.every(row => Array.isArray(row) && row.length === 1 && bounded(row[0], 3))))
          throw new Error("Invalid rigid object coefficients");
        const [a, b, c, d] = rows;
        const derivativeBound = a.slice(3).reduce((sum, x, j) =>
          sum + 3 * Math.abs(x) + 2 * Math.abs(b[j+3]) + Math.abs(c[j+3]), 0);
        function verify(left, right, depth) {
          const u = (left + right) / 2;
          const norm = Math.hypot(...a.slice(3).map((x, j) =>
            ((x * u + b[j+3]) * u + c[j+3]) * u + d[j+3]));
          if (norm < 1e-8) throw new Error("Degenerate object phase rotation");
          if (norm - (right - left) * derivativeBound / 2 >= 1e-8) return;
          if (depth >= 16) throw new Error("Cannot bound object phase rotation away from zero");
          verify(left, u, depth+1);
          verify(u, right, depth+1);
        }
        verify(0, 1, 0);
        for (const u of [0, 1]) {
          // A single noncyclic interval exposes its right endpoint even on a cyclic seam.
          const sample = sampleSerializedMaterialPhase({
            version: track.version, cyclic: false, coefficients: [rows],
            rotationDelta: delta && [delta], rotationTopology: track.rotationTopology,
          }, u, false, 2, 7);
          const key = keys[(i + u) % count];
          const sign = sample.slice(3).reduce((dot, q, j) => dot + q * key[j+3], 0) < 0 ? -1 : 1;
          if (sample.some((x, j) => Math.abs(x - key[j] * (j < 3 ? 1 : sign)) > 1e-6))
            throw new Error("Object phase does not reproduce its pose keys");
        }
      }
      const contacts = Object.entries(object.localContacts ?? {});
      if (Array.isArray(object.localContacts) || contacts.length !== 2
          || contacts.some(([name, v]) => !name.trim() || !vector(v, 3)))
        throw new Error("Unsupported object contact geometry");
      if (Object.hasOwn(object, "solidGeometry")) {
        const solid = object.solidGeometry;
        if (solid?.version !== 1 || solid.provenance !== "inferred"
            || typeof solid.inferenceBasis !== "string" || !solid.inferenceBasis.trim()
            || !Array.isArray(solid.capsules) || !solid.capsules.length
            || solid.capsules.some(c => !vector(c?.start, 3) || !vector(c.end, 3)
              || !Number.isFinite(Math.fround(c.radiusMeters)) || !Number.isFinite(c.radiusMeters)
              || Math.fround(c.radiusMeters) <= 0))
          throw new Error("Unsupported object solid geometry");
      }
    }

    // Direct JavaScript port of buildSingleLowPolyMesh in SkeletonMotionPreview.kt.
    const wearExactGeometry = new THREE.BufferGeometry();
    const wearExactMesh = new THREE.Mesh(
      wearExactGeometry,
      new THREE.MeshBasicMaterial({
        vertexColors: true,
        side: THREE.FrontSide,
        toneMapped: false,
      })
    );
    wearExactMesh.visible = false;
    scene.add(wearExactMesh);
    let wearStableBodyProportions = null;
    const wearStableSegmentLengths = new Map();
    let wearDimensionFrames = null;

    const wearLimbs = [
      ["left_hip", "left_knee", .27, .215, .46, 1.38, .34],
      ["left_knee", "left_ankle", .225, .135, .44, 1.18, .46],
      ["right_hip", "right_knee", .27, .215, .46, 1.38, .34],
      ["right_knee", "right_ankle", .225, .135, .44, 1.18, .46],
      ["left_shoulder", "left_elbow", .30, .225, .44, 1.42, .30],
      ["left_elbow", "left_wrist", .235, .175, .42, 1.16, .40],
      ["right_shoulder", "right_elbow", .30, .225, .44, 1.42, .30],
      ["right_elbow", "right_wrist", .235, .175, .42, 1.16, .40],
    ];
    const wearCapNames = new Set([
      "left_hip", "right_hip", "left_shoulder", "right_shoulder",
      "left_elbow", "right_elbow", "left_wrist", "right_wrist",
      "left_knee", "right_knee",
      "left_ankle", "right_ankle",
    ]);
    let wearCurrentSides = new Map();
    let wearLastDirections = new Map();
    let wearStableSidesByFrame = null;
    let wearStableFrames = null;
    let wearStableBodyAxesByFrame = null;

    function wearBindClipDimensions(frames) {
      if (wearDimensionFrames === frames) return;
      wearDimensionFrames = frames;
      wearStableBodyProportions = { hipWidth: 0, shoulderWidth: 0 };
      wearStableSegmentLengths.clear();
      const length = (a, b) => Math.hypot(...a.map((value, index) => value - b[index]));
      for (const frame of frames ?? []) {
        const joints = frame.joints ?? {};
        const required = ["left_hip", "right_hip", "left_shoulder", "right_shoulder"];
        if (!required.every(name => Array.isArray(joints[name])
          && joints[name].length === 3 && joints[name].every(Number.isFinite))) continue;
        const hipWidth = length(joints.right_hip, joints.left_hip);
        const shoulderWidth = length(joints.right_shoulder, joints.left_shoulder);
        if (hipWidth <= .0001 || shoulderWidth <= .0001) continue;
        wearStableBodyProportions = { hipWidth, shoulderWidth };
        for (const [start, end] of [...wearLimbs,
          ["neck", "head"], ["left_wrist", "left_hand"], ["right_wrist", "right_hand"]]) {
          if (joints[start] && joints[end]) {
            wearStableSegmentLengths.set(`${start}->${end}`, length(joints[start], joints[end]));
          }
        }
        break;
      }
    }

    function wearUnit(vector, fallback) {
      return vector.lengthSq() > 1e-8 ? vector.normalize() : fallback.clone();
    }

    const WEAR_DISPLAY_FOOT_PROFILE_VERSION = 4;

    function wearDisplayFootProfileVersion(profile) {
      // Display-only version: the stored profile still owns the physical cage
      // (sole contact and material binding). A valid native geometry without a
      // stored profile also renders the approved shared shell: missing width
      // metadata is not permission to show the legacy upper. Older valid
      // profiles render the approved shell without being migrated, while an
      // explicitly invalid profile keeps the legacy display safely.
      if (profile == null) return WEAR_DISPLAY_FOOT_PROFILE_VERSION;
      if (!Number.isInteger(profile.version) || profile.version < 1) return 0;
      return Math.max(profile.version, WEAR_DISPLAY_FOOT_PROFILE_VERSION);
    }

    function wearAxes(joints) {
      const hipSide = joints.left_hip && joints.right_hip
        ? joints.right_hip.clone().sub(joints.left_hip)
        : null;
      const shoulderSide = joints.left_shoulder && joints.right_shoulder
        ? joints.right_shoulder.clone().sub(joints.left_shoulder)
        : null;
      const side = wearUnit(
        hipSide ?? shoulderSide ?? new THREE.Vector3(1, 0, 0),
        new THREE.Vector3(1, 0, 0)
      );
      const up = joints.pelvis && joints.neck
        ? wearUnit(joints.neck.clone().sub(joints.pelvis), new THREE.Vector3(0, 1, 0))
        : new THREE.Vector3(0, 1, 0);
      return {
        side,
        up,
        forward: wearUnit(side.clone().cross(up), new THREE.Vector3(0, 0, 1)),
      };
    }

    function wearStableSide(direction, axes) {
      const side = axes.side.clone().addScaledVector(direction, -axes.side.dot(direction));
      if (side.length() > .18) return side.normalize();
      const forward = axes.forward.clone().addScaledVector(direction, -axes.forward.dot(direction));
      if (forward.length() > .18) return forward.normalize();
      return wearUnit(
        axes.up.clone().addScaledVector(direction, -axes.up.dot(direction)),
        axes.forward
      );
    }

    function wearSpineRingAxes(previous, center, next, bodyAxes) {
      const tangent = wearUnit(
        next.clone().sub(previous),
        wearUnit(next.clone().sub(center), bodyAxes.up)
      );
      const side = wearUnit(
        bodyAxes.side.clone().addScaledVector(tangent, -bodyAxes.side.dot(tangent)),
        bodyAxes.side
      );
      return {
        side,
        up: tangent,
        forward: wearUnit(side.clone().cross(tangent), bodyAxes.forward),
      };
    }

    function wearAlignRingAxes(reference, candidate) {
      const up = candidate.up;
      let side = candidate.side;
      if (side.dot(reference.side) < 0) {
        side = side.clone().multiplyScalar(-1);
      }
      return {
        side,
        up,
        forward: wearUnit(side.clone().cross(up), candidate.forward),
      };
    }

    function wearCoordinateLegSides(joints, sides, referenceSides = null) {
      for (const leg of ["left", "right"]) {
        const hip = joints[`${leg}_hip`];
        const knee = joints[`${leg}_knee`];
        const ankle = joints[`${leg}_ankle`];
        const toe = joints[`${leg}_foot`];
        if (!hip || !knee || !ankle || !toe) continue;
        const thigh = knee.clone().sub(hip);
        const shin = ankle.clone().sub(knee);
        const foot = toe.clone().sub(ankle);
        if (Math.min(thigh.lengthSq(), shin.lengthSq(), foot.lengthSq()) < 1e-8) continue;
        thigh.normalize(); shin.normalize(); foot.normalize();
        const thighKey = `${leg}_hip->${leg}_knee`;
        const shinKey = `${leg}_knee->${leg}_ankle`;
        const footKey = `${leg}_ankle->${leg}_foot`;
        const ankleSide = foot.clone().cross(shin.clone().negate());
        const kneeSide = thigh.clone().cross(shin);
        // One transverse axis belongs to the leg's knee hinge. The ankle
        // plane supplies its direction and the straight-knee fallback.
        const ankleReference = ankleSide.lengthSq() > 1e-8
          ? ankleSide.normalize()
          : null;
        const previous = referenceSides?.get(shinKey);
        const transported = previous?.clone().addScaledVector(shin, -previous.dot(shin));
        const reference = transported && transported.lengthSq() > 1e-8
          ? transported.normalize() : ankleReference;
        // sin(20 degrees): below this bend, positional noise is amplified
        // into apparent axial rotation. Transport the established frame.
        const bend = kneeSide.length();
        let side = bend > .342 ? kneeSide.multiplyScalar(1 / bend) : reference?.clone();
        if (!side) continue;
        if (reference && side.dot(reference) < 0) side.negate();
        // A nearly straight knee has no reliable bend plane. Keep its
        // transported frame, and acquire an observed plane gradually.
        if (reference && previous) {
          const confidence = Math.max(0, Math.min(1, (bend - .342) / .3));
          side = reference.clone().lerp(side, .2 * confidence).normalize();
        }
        sides.set(thighKey, side.clone());
        sides.set(shinKey, side.clone());
        // A knee bend plane cannot observe shoe roll. Transport the foot's
        // own axis; explicitly exported sole axes still override this fallback.
        const previousFoot = referenceSides?.get(footKey);
        const footSide = previousFoot
          ? previousFoot.clone().addScaledVector(foot, -previousFoot.dot(foot))
          : ankleReference?.clone();
        sides.set(footKey, wearUnit(footSide ?? side.clone(), ankleReference ?? side));
      }
      return sides;
    }

    function wearLimbSides(joints, axes, preferredSides = null) {
      const current = new Map();
      const directions = new Map();
      for (const [startName, endName] of wearLimbs) {
        if (!joints[startName] || !joints[endName]) continue;
        const direction = joints[endName].clone().sub(joints[startName]);
        if (direction.lengthSq() <= 1e-8) continue;
        direction.normalize();
        const key = `${startName}->${endName}`;
        directions.set(key, direction.clone());
        const preferred = preferredSides?.get(key);
        const projected = preferred
          ? preferred.clone().addScaledVector(direction, -preferred.dot(direction))
          : null;
        current.set(
          key,
          projected && projected.lengthSq() > 1e-8
            ? projected.normalize()
            : wearStableSide(direction, axes)
        );
      }
      if (preferredSides?.has("left_knee->left_ankle") || preferredSides?.has("right_knee->right_ankle")) {
        for (const leg of ["left", "right"]) {
          const key = `${leg}_ankle->${leg}_foot`;
          if (preferredSides.has(key)) current.set(key, preferredSides.get(key));
        }
      } else {
        wearCoordinateLegSides(joints, current, preferredSides);
      }
      wearCurrentSides = current;
      wearLastDirections = directions;
      return current;
    }

    function wearBuildStableSidesByFrame() {
      let previousSides = new Map();
      const directionsByFrame = [];
      const previousRenderFrame = activeRenderFrame;
      const result = (playbackState.frames ?? []).map((frame) => {
        activeRenderFrame = frame;
        const joints = {};
        const frameTranslation = getFrameTranslation(frame);
        for (const [name, point] of Object.entries(frame.joints)) {
          joints[name] = toWorldPoint(point, frameTranslation, fixedRoot, true, name);
        }
        const axes = wearAxes(joints);
        const currentSides = new Map();
        const directions = new Map();
        for (const [startName, endName] of wearLimbs) {
          if (!joints[startName] || !joints[endName]) continue;
          const direction = joints[endName].clone().sub(joints[startName]);
          if (direction.lengthSq() <= 1e-8) continue;
          direction.normalize();
          const key = `${startName}->${endName}`;
          const previous = previousSides.get(key);
          directions.set(key, direction.clone());
          const transported = previous
            ? previous.clone().addScaledVector(direction, -previous.dot(direction))
            : null;
          let side = transported && transported.lengthSq() > 1e-8
            ? transported.normalize()
            : wearStableSide(direction, axes);
          if (previous && side.dot(previous) < 0) side.multiplyScalar(-1);
          currentSides.set(key, side);
        }
        wearCoordinateLegSides(joints, currentSides, previousSides);
        wearApplyExportedSoleSides(frame, currentSides);
        previousSides = currentSides;
        directionsByFrame.push(directions);
        return currentSides;
      });
      if (playbackState.loopable && result.length > 1) {
        // A transported frame accumulates roll around a closed path. Spread
        // that residual over the cycle, rather than releasing it at restart.
        const last = result.length - 1;
        for (const [key, firstSide] of result[0]) {
          const firstAxis = directionsByFrame[0].get(key);
          const lastAxis = directionsByFrame[last].get(key);
          const lastSide = result[last].get(key);
          if (!firstAxis || !lastAxis || !lastSide) continue;
          const transported = lastSide.clone().applyQuaternion(
            new THREE.Quaternion().setFromUnitVectors(lastAxis, firstAxis));
          const residual = Math.atan2(firstAxis.dot(
            new THREE.Vector3().crossVectors(transported, firstSide)), transported.dot(firstSide));
          result.forEach((sides, index) => {
            const side = sides.get(key), axis = directionsByFrame[index].get(key);
            if (side && axis) sides.set(key, side.clone().applyAxisAngle(axis, residual * index / result.length));
          });
        }
      }
      activeRenderFrame = previousRenderFrame;
      return result;
    }

    function wearBuildStableBodyAxesByFrame() {
      const previousRenderFrame = activeRenderFrame;
      const rawAxes = (playbackState.frames ?? []).map((frame) => {
        activeRenderFrame = frame;
        const joints = {};
        const frameTranslation = getFrameTranslation(frame);
        for (const [name, point] of Object.entries(frame.joints)) {
          joints[name] = toWorldPoint(point, frameTranslation, fixedRoot, true, name);
        }
        return wearAxes(joints);
      });
      activeRenderFrame = previousRenderFrame;
      const radius = 3;
      return rawAxes.map((centerAxes, frameIndex) => {
        const side = new THREE.Vector3();
        const up = new THREE.Vector3();
        for (
          let sampleIndex = Math.max(0, frameIndex - radius);
          sampleIndex <= Math.min(rawAxes.length - 1, frameIndex + radius);
          sampleIndex += 1
        ) {
          const weight = radius + 1 - Math.abs(sampleIndex - frameIndex);
          const sample = rawAxes[sampleIndex];
          side.addScaledVector(
            sample.side,
            sample.side.dot(centerAxes.side) < 0 ? -weight : weight
          );
          up.addScaledVector(sample.up, sample.up.dot(centerAxes.up) < 0 ? -weight : weight);
        }
        const stableUp = wearUnit(up, centerAxes.up);
        const stableSide = wearUnit(
          side.addScaledVector(stableUp, -side.dot(stableUp)),
          centerAxes.side
        );
        return {
          side: stableSide,
          up: stableUp,
          forward: wearUnit(stableSide.clone().cross(stableUp), centerAxes.forward),
        };
      });
    }

    function inspectWearExactLimbOrientations() {
      return [...wearCurrentSides.entries()].map(([key, side]) => ({
        key,
        side: side.toArray(),
        direction: wearLastDirections.get(key)?.toArray() ?? null,
      }));
    }

    function wearMeshData() {
      return { vertices: [], faces: [] };
    }

    function wearPhysicalShoeMesh(ankle, foot, axes, footScale, nativeSideGeometry) {
      // The authoritative 26-vertex / 48-triangle native cage used for
      // material binding and sole contact. The displayed shell is a separate
      // render surface and must never replace this topology.
      const mesh = wearMeshData();
      wearShoe(mesh, ankle, foot, axes, footScale, 'primary', null, null, null,
        {forward: axes.forward.toArray(), side: axes.side.toArray()},
        nativeSideGeometry, false, 0, true);
      return mesh;
    }

    function wearLowestRegionSolePoint(mesh, ankle, toe, sideAxis, regionRole, normal) {
      // Mirror native_shoe_region_candidates/native_lowest_admissible_sole_point:
      // choose the lowest admissible sole vertex for the episode's anatomical
      // region on the actual calibrated shoe pose. A forefoot pivot or a
      // lateral edge keeps the sampled orientation; no fixed anchor and no
      // flattened normal is imposed.
      if (!mesh || !Array.isArray(mesh.vertices) || mesh.vertices.length === 0) return null;
      if (!ankle || !toe || !sideAxis || !normal) return null;
      const role = ['forefoot', 'heel', 'full_sole'].includes(regionRole)
        ? regionRole : 'full_sole';
      const bone = toe.clone().sub(ankle);
      const boneLength = bone.length();
      if (!(boneLength > 1e-9)) return null;
      const forward = bone.multiplyScalar(1 / boneLength);
      const normalLength = normal.length();
      if (!(normalLength > 1e-9)) return null;
      const unitNormal = normal.clone().multiplyScalar(1 / normalLength);
      let best = null, bestDistance = Number.POSITIVE_INFINITY;
      for (const vertex of mesh.vertices) {
        const along = vertex.clone().sub(ankle).dot(forward);
        if (role === 'forefoot' && along < boneLength - 1e-8) continue;
        if (role === 'heel' && along > 1e-8) continue;
        const distance = vertex.dot(unitNormal);
        if (distance < bestDistance) {
          best = vertex.clone();
          bestDistance = distance;
        }
      }
      return best;
    }

    function wearVertex(mesh, point) {
      mesh.vertices.push(point);
      return mesh.vertices.length - 1;
    }

    function wearFace(mesh, indices, fill) {
      mesh.faces.push({ indices, fill });
    }

    function wearTorsoRing(
      mesh, center, side, depth, halfWidth, halfDepth,
      latWidthScale, latDepthScale, erectorWidthScale, erectorDepthScale,
      grooveWidthScale, grooveDepthScale, backDepthTracker = null,
      backDepthBoost = 1.0, backCenterBias = null, minBackDepth = null,
      cornerBevel = 0
    ) {
      const latScale = Math.max(1.0, Math.min(1.18, latWidthScale));
      const frontDepth = Math.max(
        halfDepth * 0.85,
        Math.min(halfDepth * 1.08, halfDepth * (0.90 + latDepthScale * 0.08))
      );
      let backDepth = Math.max(
        halfDepth * 0.86,
        Math.min(halfDepth * 1.12, halfDepth * (0.92 + erectorDepthScale * 0.04))
      ) * backDepthBoost;
      if (backDepthTracker && backDepthTracker.value > 0) {
        backDepth = Math.max(backDepth, backDepthTracker.value);
      }
      if (minBackDepth != null) {
        backDepth = Math.max(backDepth, minBackDepth);
      }
      if (backDepthTracker) {
        backDepthTracker.value = Math.max(backDepthTracker.value, backDepth);
      }
      const width = halfWidth * latScale;
      return wearDirectionalRing(
        mesh, center, side, depth, width, frontDepth, backDepth, backCenterBias, cornerBevel
      );
    }

    function wearDirectionalRing(
      mesh, center, side, depth, halfWidth, frontDepth, backDepth,
      backCenterBias = null, cornerBevel = 0, backWidthScale = 1, roundedProfile = false,
      frontWidthScale = 1
    ) {
      const backCenter = backCenterBias ? center.clone().add(backCenterBias) : center;
      const backHalfWidth = halfWidth * Math.max(1, backWidthScale);
      const frontHalfWidth = halfWidth * frontWidthScale;
      if (roundedProfile) {
        // Eight elliptical facets keep volume without the beveled box's broad flat front.
        return [[.94,.34],[.15,.99],[-.15,.99],[-.94,.34],
          [-.94,-.34],[-.15,-.99],[.15,-.99],[.94,-.34]].map(([x,z]) =>
          wearVertex(mesh, (z < 0 ? backCenter : center).clone()
            .addScaledVector(side, x * (z < 0 ? backHalfWidth : halfWidth))
            .addScaledVector(depth, z * (z < 0 ? backDepth : frontDepth))));
      }
      const corners = [
        center.clone().addScaledVector(side, frontHalfWidth).addScaledVector(depth, frontDepth),
        center.clone().addScaledVector(side, -frontHalfWidth).addScaledVector(depth, frontDepth),
        backCenter.clone().addScaledVector(side, -backHalfWidth).addScaledVector(depth, -backDepth),
        backCenter.clone().addScaledVector(side, backHalfWidth).addScaledVector(depth, -backDepth),
      ];
      const bevel = Math.max(0, Math.min(.45, cornerBevel));
      const outline = bevel > 0 ? corners.flatMap((corner, index) => [
        corner.clone().lerp(corners[(index + 3) % 4], bevel),
        corner.clone().lerp(corners[(index + 1) % 4], bevel),
      ]) : corners;
      return outline.map(point => wearVertex(mesh, point));
    }

    function wearRing(mesh, center, side, depth, halfWidth, halfDepth, sides) {
      return Array.from({ length: Math.max(4, sides) }, (_, index) => {
        const angle = 2 * Math.PI * index / sides;
        return wearVertex(
          mesh,
          center.clone()
            .addScaledVector(side, Math.cos(angle) * halfWidth)
            .addScaledVector(depth, Math.sin(angle) * halfDepth)
        );
      });
    }

    function wearSmoothTorsoTube(mesh, rings, fill, jointStart) {
      // Corner cutting rounds the longitudinal surface without overshooting the observed tube.
      const rounded = [rings[0]], progress = [0];
      for (let index = 0; index < rings.length - 1; index += 1) {
        const lower = rings[index], upper = rings[index + 1];
        for (const t of [.5]) {
          rounded.push(lower.map((vertex, corner) => wearVertex(
            mesh, mesh.vertices[vertex].clone().lerp(mesh.vertices[upper[corner]], t)
          )));
          progress.push(index + t);
        }
        // Keep the shoulder socket ring from shrinking away from its joint caps.
        if (index + 1 === jointStart - 2) {
          rounded.push(upper);
          progress.push(index + 1);
        }
      }
      rounded.push(rings[rings.length - 1]);
      progress.push(rings.length - 1);
      for (let index = 0; index < rounded.length - 1; index += 1) {
        wearStrip(mesh, rounded[index], rounded[index + 1],
          (progress[index] + progress[index + 1]) * .5 >= jointStart ? "joint" : fill);
      }
    }

    function wearStrip(mesh, lower, upper, fill) {
      if (upper.length === lower.length * 2) {
        for (let i=0; i<lower.length; i++) {
          const next=(i+1)%lower.length;
          wearFace(mesh,[lower[i],upper[i*2],upper[i*2+1]],fill);
          wearFace(mesh,[lower[i],upper[i*2+1],upper[next*2],lower[next]],fill);
        }
        return;
      }
      if (lower.length === upper.length * 2) {
        for (let i=0; i<upper.length; i++) {
          const next=(i+1)%upper.length;
          wearFace(mesh,[lower[i*2],upper[i],lower[i*2+1]],fill);
          wearFace(mesh,[lower[i*2+1],upper[i],upper[next],lower[next*2]],fill);
        }
        return;
      }
      const count = Math.min(lower.length, upper.length);
      for (let index = 0; index < count; index += 1) {
        const next = (index + 1) % count;
        wearFace(mesh, [lower[index], upper[index], upper[next], lower[next]], fill);
      }
    }

    function wearCap(mesh, ring, fill) {
      if (ring.length === 3 || ring.length === 4) {
        wearFace(mesh, ring, fill);
        return;
      }
      for (let index = 1; index < ring.length - 1; index += 1) {
        wearFace(mesh, [ring[0], ring[index], ring[index + 1]], fill);
      }
    }

    function wearFan(mesh, center, ring, fill) {
      for (let index = 0; index < ring.length; index += 1) {
        wearFace(mesh, [center, ring[index], ring[(index + 1) % ring.length]], fill);
      }
    }

    function wearNeutralHeadPitchJoint(neck, head, upperSpine, side) {
      if (!upperSpine) return head.clone();
      const torso = neck.clone().sub(upperSpine);
      const delta = head.clone().sub(neck);
      if (torso.length() < 1e-4 || delta.length() < 1e-4) return head.clone();
      torso.normalize();
      const pitchAxis = side.clone().addScaledVector(torso, -side.dot(torso));
      if (pitchAxis.length() < 1e-6) return head.clone();
      // Remove the SMPL rest offset, preserving measured nods and lateral head motion.
      return neck.clone().add(delta.applyAxisAngle(pitchAxis.normalize(), -Math.PI / 6));
    }

    function wearSphere(mesh, center, axes, radius, fill) {
      const bottom = wearVertex(mesh, center.clone().addScaledVector(axes.up, -radius));
      const top = wearVertex(mesh, center.clone().addScaledVector(axes.up, radius));
      const lower = wearRing(
        mesh, center.clone().addScaledVector(axes.up, -radius * .50),
        axes.side, axes.forward, radius * .866, radius * .866, 8
      );
      const upper = wearRing(
        mesh, center.clone().addScaledVector(axes.up, radius * .50),
        axes.side, axes.forward, radius * .866, radius * .866, 8
      );
      wearFan(mesh, bottom, lower, fill);
      wearStrip(mesh, lower, upper, fill);
      wearFan(mesh, top, [...upper].reverse(), fill);
    }

    function wearAnkleBall(mesh, center, axes, radius, fill) {
      // Broad facets match the body; buried polar subdivisions do not improve
      // the exposed silhouette.
      const sides = 10;
      const latitudes = [[-.70710678, .70710678], [0, 1], [.70710678, .70710678]];
      const rings = latitudes.map(([height, scale]) =>
        wearRing(
          mesh, center.clone().addScaledVector(axes.up, radius * height),
          axes.side, axes.forward, radius * scale, radius * scale, sides));
      const bottom = wearVertex(mesh, center.clone().addScaledVector(axes.up, -radius));
      const top = wearVertex(mesh, center.clone().addScaledVector(axes.up, radius));
      wearFan(mesh, bottom, rings[0], fill);
      for (let index = 0; index < rings.length - 1; index += 1) {
        wearStrip(mesh, rings[index], rings[index + 1], fill);
      }
      wearFan(mesh, top, [...rings[rings.length - 1]].reverse(), fill);
    }

    function wearClearance(name, width) {
      if (!wearCapNames.has(name)) return 0;
      if (name.includes("hip")) return width * .12;
      if (name.includes("shoulder")) return width * .12;
      if (name.includes("ankle")) return width * .40;
      return width * .08;
    }

    function wearAnkleJointCapRadius(width) {
      // Slightly smaller than the shin cross-section so the joint sphere nests
      // inside the shin instead of bulging past it and stitching a zigzag seam.
      // width is shinLength*.165; the shin half-width is shinLength*.0675 and
      // its half-depth *.0594, so *.36 lands at ~88% of the half-width and is
      // flush with the half-depth.
      return width * .36;
    }

    function wearSegment(
      mesh, start, end, axes, startWidth, endWidth, depthScale, fill,
      startInset = 0, endInset = 0, preferredSide = null,
      muscleBulgeScale = 1, muscleBulgePosition = .5, roundEnd = false
    ) {
      const segment = end.clone().sub(start);
      const length = segment.length();
      if (length <= .0001) return;
      const direction = segment.multiplyScalar(1 / length);
      const maxInset = length * .15;
      const safeStart = start.clone().addScaledVector(direction, Math.min(startInset, maxInset));
      const safeEnd = end.clone().addScaledVector(direction, -Math.min(endInset, maxInset));
      if (safeEnd.distanceToSquared(safeStart) <= 1e-8) return;
      const projected = preferredSide
        ? preferredSide.clone().addScaledVector(direction, -preferredSide.dot(direction))
        : wearStableSide(direction, axes);
      const side = wearUnit(projected, wearStableSide(direction, axes));
      const depth = wearUnit(side.clone().cross(direction), axes.forward);
      const limbRing = (center, width) =>
        wearDirectionalRing(mesh, center, side, depth, width * .5,
          width * depthScale, width * depthScale, null, .30);
      const lower = limbRing(safeStart, startWidth);
      const upper = limbRing(safeEnd, endWidth);
      if (muscleBulgeScale > 1) {
        const position = Math.max(.2, Math.min(.8, muscleBulgePosition));
        const center = safeStart.clone().lerp(safeEnd, position);
        const interpolatedWidth = startWidth + (endWidth - startWidth) * position;
        const bulgeWidth = Math.max(startWidth, endWidth, interpolatedWidth)
          * muscleBulgeScale;
        const middle = limbRing(center, bulgeWidth);
        wearStrip(mesh, lower, middle, fill);
        wearStrip(mesh, middle, upper, fill);
      } else {
        wearStrip(mesh, lower, upper, fill);
      }
      wearCap(mesh, lower, fill);
      if (roundEnd) {
        const tip = wearVertex(mesh, safeEnd.clone().addScaledVector(direction, endWidth * .25));
        wearFan(mesh, tip, [...upper].reverse(), fill);
      } else {
        wearCap(mesh, [...upper].reverse(), fill);
      }
    }

    function wearShoeUpper(mesh, rings, side, up, halfWidth, height, footProfile = false, socketCenter = null) {
      // Keep the four lower bevel/sole vertices of every ring authoritative.
      // widthScale must match each ring's own sole width fraction; taper narrows
      // the roof and rise sets its height above that ring's sole. Heel and
      // instep carry volume so the foot meets the shin at the ankle, while the
      // toe keeps a blunt, thicker box instead of a thin forward wedge.
      const upperProfile = footProfile ? [
        [.68, .70, .90],
        [1, .75, .60],
        [.80, .85, .25],
      ] : [
        [.78, .70, .95],
        [1, .62, 1.01],
        [.76, .94, .45],
      ];
      rings.forEach((ring, index) => {
        const [widthScale, taper, rise] = upperProfile[index];
        const soleCenter = mesh.vertices[ring[5]].clone().lerp(mesh.vertices[ring[6]], .5);
        const width = halfWidth * widthScale;
        const roofCenter = soleCenter.clone();
        if (socketCenter && index < 2) {
          roofCenter.addScaledVector(side, socketCenter.clone().sub(soleCenter).dot(side));
        }
        const topRight = roofCenter.clone().addScaledVector(side, width * taper)
          .addScaledVector(up, 2 * height * rise);
        const topLeft = roofCenter.clone().addScaledVector(side, -width * taper)
          .addScaledVector(up, 2 * height * rise);
        const bottomRight = soleCenter.clone().addScaledVector(side, width);
        const bottomLeft = soleCenter.clone().addScaledVector(side, -width);
        mesh.vertices[ring[0]] = topRight.clone().lerp(bottomRight, .30);
        mesh.vertices[ring[1]] = topRight.clone().lerp(topLeft, .30);
        mesh.vertices[ring[2]] = topLeft.clone().lerp(topRight, .30);
        mesh.vertices[ring[3]] = topLeft.clone().lerp(bottomLeft, .30);
      });
    }


    function wearNativeShoeUpper(mesh, rings, side, up, forward, halfWidth, widthScales, height, socketCenter) {
      // Low-poly tapered foot crown, matching the Python/Kotlin native mesh:
      // tall rounded heel (meeting the ankle), short instep plateau, low
      // rounded toe. Only the upper vertices (0-3) move; the lower bevel/sole
      // vertices (4-7) stay the authoritative contact surface. The two end
      // crowns are inset longitudinally to match the sloped heel/toe caps.
      const taper = [.58, .72, .40];
      const rise = [1, .78, .26];
      const last = rings.length - 1;
      rings.forEach((ring, index) => {
        const soleCenter = mesh.vertices[ring[5]].clone().lerp(mesh.vertices[ring[6]], .5);
        const roofCenter = soleCenter.clone();
        if (socketCenter && index < 2) {
          roofCenter.addScaledVector(side, socketCenter.clone().sub(soleCenter).dot(side));
        }
        if (index === 0) roofCenter.addScaledVector(forward, height * .55);
        else if (index === last) roofCenter.addScaledVector(forward, -height * .55);
        const w = side.clone().multiplyScalar(halfWidth * widthScales[index]);
        const topRight = roofCenter.clone().addScaledVector(w, taper[index])
          .addScaledVector(up, 2 * height * rise[index]);
        const topLeft = roofCenter.clone().addScaledVector(w, -taper[index])
          .addScaledVector(up, 2 * height * rise[index]);
        const bottomRight = soleCenter.clone().add(w);
        const bottomLeft = soleCenter.clone().addScaledVector(w, -1);
        mesh.vertices[ring[0]] = topRight.clone().lerp(bottomRight, .30);
        mesh.vertices[ring[1]] = topRight.clone().lerp(topLeft, .30);
        mesh.vertices[ring[2]] = topLeft.clone().lerp(topRight, .30);
        mesh.vertices[ring[3]] = topLeft.clone().lerp(bottomLeft, .30);
      });
    }


    function wearShoeCageAt(mesh, rings, fraction) {
      // The three cage rings stay the sole/contact authority. This only samples
      // their upper control points for the smoother visible shell.
      const lowerRing = fraction <= .36 ? 0 : 1;
      const upperRing = lowerRing + 1;
      const spanStart = lowerRing === 0 ? 0 : .36;
      const spanEnd = lowerRing === 0 ? .36 : 1;
      const t = Math.max(0, Math.min(1, (fraction - spanStart) / (spanEnd - spanStart)));
      return rings[lowerRing].map((index, corner) =>
        mesh.vertices[index].clone().lerp(mesh.vertices[rings[upperRing][corner]], t)
      );
    }

    function wearFootShell(mesh, rings, side, up, forward, halfWidth, fill, socketCenter = null, socketRadius = 0, shinAxis = null) {
      // Render-only bare foot in the same low-poly vocabulary as the hands.
      // The 26-vertex physical cage stays the sole/contact authority: the
      // shell reuses the cage's lower four points of every section (bevel and
      // ground edge), so the visible foot is one continuous faceted form from
      // the ground to the instep instead of an upper floating on a separate
      // sole band. Only the physical bottom quads are drawn separately by
      // wearShoeLowerBand; the shell leaves that face open and the two meet at
      // the exact shared ground-edge vertices (no coplanar or fighting faces).
      //
      // The crown above the sole is tapered per section: a low narrow heel,
      // a wider instep/ball, and a low rounded toe. Bottom points are never
      // moved, so the contact footprint and floor behavior are unchanged.
      const heelSole = mesh.vertices[rings[0][5]].clone()
        .add(mesh.vertices[rings[0][6]]).multiplyScalar(.5);
      const toeSole = mesh.vertices[rings[2][5]].clone()
        .add(mesh.vertices[rings[2][6]]).multiplyScalar(.5);
      let soleForward = wearUnit(toeSole.clone().sub(heelSole), forward);
      if (soleForward.dot(forward) < 0) soleForward.negate();
      const soleSide = wearUnit(
        side.clone().addScaledVector(soleForward, -side.dot(soleForward)), side
      );
      let soleUp = soleSide.clone().cross(soleForward);
      if (soleUp.dot(up) < 0) soleUp.negate();
      soleUp = wearUnit(soleUp, up);
      // fraction along the authoritative sole, crown height above its ground
      // plane, and crown lateral scale above the fixed sole edge.
      const stationDefs = [
        { fraction: 0, topAboveSole: .034, crownWidth: .80 },
        { fraction: .20, topAboveSole: .043, crownWidth: .96 },
        { fraction: .46, topAboveSole: .044, crownWidth: 1.10 },
        { fraction: .70, topAboveSole: .038, crownWidth: 1.08 },
        { fraction: .88, topAboveSole: .030, crownWidth: .90 },
        { fraction: 1, topAboveSole: .020, crownWidth: .58 },
      ];
      const footRings = [];
      for (const def of stationDefs) {
        const cage = wearShoeCageAt(mesh, rings, def.fraction);
        const soleCenter = cage[5].clone().add(cage[6]).multiplyScalar(.5);
        const rightWidth = Math.max(1e-4, cage[7].clone().sub(soleCenter).dot(soleSide));
        const leftWidth = Math.min(-1e-4, cage[4].clone().sub(soleCenter).dot(soleSide));
        const bottomY = Math.max(0, cage[7].clone().sub(soleCenter).dot(soleUp));
        const topY = Math.max(bottomY + .008, def.topAboveSole);
        const span = topY - bottomY;
        // Eight-facet hand profile above the fixed lower band. The four lower
        // slots are the physical cage vertices themselves (left bevel, left
        // ground, right ground, right bevel); only the crown is new.
        const ring = [];
        for (const [lateral, vertical] of [
          [.99, .40], [.42, 1.0], [-.42, 1.0], [-.99, .40],
        ]) {
          const width = lateral >= 0 ? rightWidth : -leftWidth;
          const heightFraction = (vertical + 1) * .5;
          ring.push(wearVertex(mesh, soleCenter.clone()
            .addScaledVector(soleSide, lateral * width * def.crownWidth)
            .addScaledVector(soleUp, bottomY + span * heightFraction)));
        }
        ring.push(wearVertex(mesh, cage[4]), wearVertex(mesh, cage[5]), wearVertex(mesh, cage[6]), wearVertex(mesh, cage[7]));
        footRings.push(ring);
      }
      for (let index = 0; index < footRings.length - 1; index += 1) {
        const lower = footRings[index], upper = footRings[index + 1];
        for (let corner = 0; corner < 8; corner += 1) {
          if (corner === 5) continue; // physical bottom quads close this edge
          const next = (corner + 1) % 8;
          wearFace(mesh, [lower[corner], upper[corner], upper[next], lower[next]], fill);
        }
      }
      const heelRing = footRings[0];
      const heelCenter = heelRing.reduce(
        (center, index) => center.add(mesh.vertices[index]), new THREE.Vector3()
      ).multiplyScalar(1 / heelRing.length);
      wearFan(mesh, wearVertex(mesh, heelCenter.clone().addScaledVector(soleForward, -.003)), heelRing, fill);
      const toeRing = footRings[footRings.length - 1];
      const toeCenter = toeRing.reduce(
        (center, index) => center.add(mesh.vertices[index]), new THREE.Vector3()
      ).multiplyScalar(1 / toeRing.length);
      wearFan(mesh, wearVertex(mesh, toeCenter), [...toeRing].reverse(), fill);
    }

    function wearShoeLowerBand(mesh, rings, fill) {
      // Only the physical bottom quads remain separate: the shell now carries
      // the sole band as part of the continuous visible foot, and these quads
      // keep the authoritative floor-contact triangles unchanged.
      for (let index = 0; index < rings.length - 1; index += 1) {
        wearFace(mesh, [rings[index][5], rings[index + 1][5],
          rings[index + 1][6], rings[index][6]], fill);
      }
    }

    function wearShoeTopBand(mesh, rings, fill) {
      // The render shell closes the whole top with its collar lid; see
      // wearFootShell. The physical dorsal vertices are unchanged for parity
      // and the forefoot lid follows them, but the ankle region lid dips to
      // expose the joint sphere band.
    }

    function wearNativeShoeV3Upper(mesh, rings, ankle, heelWorld, toeWorld,
                                  side, up, halfWidth, height, ankleRadius = 0) {
      // v3 visible form. Bottom vertices 5/6 keep the v2 sole contact
      // positions exactly; the remaining six points define one flat upper
      // plane with a sloped side to a low rounded toe in the measured sole
      // frame. This keeps real contact and material bindings unchanged.
      const soleVector = toeWorld.clone().sub(heelWorld);
      const soleLength = soleVector.length();
      const soleForward = wearUnit(soleVector, new THREE.Vector3(0, 0, 1));
      const soleSide = wearUnit(
        side.clone().addScaledVector(soleForward, -side.dot(soleForward)), side);
      let soleUp = wearUnit(soleSide.clone().cross(soleForward), up);
      if (soleUp.dot(up) < 0) soleUp.negate();
      const ankleHeight = Math.max(0.001, ankle.clone().sub(heelWorld).dot(soleUp));
      const ankleLateral = ankle.clone().sub(heelWorld).dot(soleSide);
      const section = [
        [.92, .78], [.55, .96], [-.55, .96], [-.92, .78],
        [-1.00, .42], [-.40, 0], [.40, 0], [1.00, .42],
      ];
      // Stations: (longitudinal fraction, half-width scale, crown scale, top
      // inset, welt-height scale). The welt keeps its own height scale so the
      // low toe crown tapers without collapsing the side wall.
      const stations = [
        [0, .42, 1.60, .02, 1.0],
        [.60, .95, .95, 0, 1.0],
        [1, .74, .50, -.01, .92],
      ];
      const socketRadius = height * .64;
      const socketTop = Math.max(ankleHeight * .55, ankleHeight - .50 * socketRadius);
      const socketHalfWidth = Math.min(halfWidth, .95 * socketRadius);
      rings.forEach((ring, ringIndex) => {
        const [, widthScale, heightScale, topInset, weltScale] = stations[ringIndex];
        const bottomCenter = mesh.vertices[ring[5]].clone()
          .add(mesh.vertices[ring[6]]).multiplyScalar(.5);
        if (ringIndex === 0) {
          // Radius-based ankle socket. Only the non-contact crown of the heel
          // ring moves; vertices 5/6 stay exactly on the measured sole. The
          // crest opens below the joint equator and narrows to the joint cap
          // width so the shared ankle sphere is buried symmetrically into the
          // foot and the shin and reads at the sides like every other joint.
          const socketCrest = [
            [.86, socketTop - .10 * socketRadius],
            [.50, socketTop],
            [-.50, socketTop],
            [-.86, socketTop - .10 * socketRadius],
          ];
          socketCrest.forEach(([lateral, height], corner) => {
            mesh.vertices[ring[corner]] = bottomCenter.clone()
              .addScaledVector(soleForward, soleLength * topInset)
              .addScaledVector(soleSide, ankleLateral + lateral * socketHalfWidth)
              .addScaledVector(soleUp, height);
          });
          mesh.vertices[ring[7]] = bottomCenter.clone()
            .addScaledVector(soleSide, ankleLateral + halfWidth * widthScale)
            .addScaledVector(soleUp, .42 * ankleHeight * weltScale);
          mesh.vertices[ring[4]] = bottomCenter.clone()
            .addScaledVector(soleSide, ankleLateral - halfWidth * widthScale)
            .addScaledVector(soleUp, .42 * ankleHeight * weltScale);
          return;
        }
        section.forEach(([lateral, vertical], corner) => {
          if (corner === 5 || corner === 6) return;
          const shift = corner < 4 ? topInset : 0;
          const scale = corner < 4 ? heightScale : weltScale;
          mesh.vertices[ring[corner]] = bottomCenter.clone()
            .addScaledVector(soleForward, soleLength * shift)
            .addScaledVector(soleSide, ankleLateral + lateral * halfWidth * widthScale)
            .addScaledVector(soleUp, vertical * ankleHeight * scale);
        });
      });
    }


    function wearBluntShellCap(mesh, ring) {
      // Chamfer a sampled ring inward so the drawn end is broad, not pointed.
      const center = new THREE.Vector3();
      ring.forEach((index) => center.add(mesh.vertices[index]));
      center.multiplyScalar(1 / ring.length);
      return ring.map((index, corner) => {
        const base = corner === 5 || corner === 6
          ? mesh.vertices[index].clone()
          : center.clone().addScaledVector(mesh.vertices[index].clone().sub(center), .82);
        return wearVertex(mesh, base);
      });
    }


    function wearFootShellV3(mesh, rings, rearTip, toeTip, ankle, side, up, halfWidth,
                            ankleRadius, fill, bluntCaps = false) {
      // Render-only low-poly shell over the authoritative 26-vertex native foot
      // cage. The physical cage keeps the sole/contact and material binding;
      // this surface is the displayed volume only.
      if (!bluntCaps) {
        // Legacy v3: Catmull-Rom through the measured cage rings.
        const fractions = [.30, .65, 1, 1.32, 1.65, 2, 2.35, 2.7, 3];
        const catmull = (p0, p1, p2, p3, t) => {
          const t2 = t * t;
          const t3 = t2 * t;
          return p1.clone().multiplyScalar(2)
            .add(p0.clone().multiplyScalar(-1).add(p2).multiplyScalar(t))
            .add(p0.clone().multiplyScalar(2).addScaledVector(p1, -5)
              .addScaledVector(p2, 4).addScaledVector(p3, -1).multiplyScalar(t2))
            .add(p0.clone().multiplyScalar(-1).addScaledVector(p1, 3)
              .addScaledVector(p2, -3).add(p3).multiplyScalar(t3))
            .multiplyScalar(.5);
        };
        const sampled = fractions.map(() => new Array(8));
        for (let corner = 0; corner < 8; corner += 1) {
          const track = [
            rearTip, mesh.vertices[rings[0][corner]], mesh.vertices[rings[1][corner]],
            mesh.vertices[rings[2][corner]], toeTip,
          ];
          fractions.forEach((t, ringIndex) => {
            const i = Math.max(0, Math.min(3, Math.floor(t)));
            const u = t - i;
            sampled[ringIndex][corner] = catmull(
              track[Math.max(i - 1, 0)], track[i], track[i + 1], track[Math.min(i + 2, 4)], u);
          });
        }
        const solidRings = sampled.map(
          (ring) => ring.map((point) => wearVertex(mesh, point)));
        for (let ringIndex = 0; ringIndex < solidRings.length - 1; ringIndex += 1) {
          wearStrip(mesh, solidRings[ringIndex], solidRings[ringIndex + 1], fill);
        }
        wearFan(mesh, wearVertex(mesh, rearTip.clone()), solidRings[0], fill);
        wearFan(mesh, wearVertex(mesh, toeTip.clone()),
          [...solidRings[solidRings.length - 1]].reverse(), fill);
        return;
      }
      // v4 compact display last. The sole strip stays on the measured contact
      // polyline (vertices 5/6 of the three cage rings), so floor contact and
      // material binding are unchanged; the visible volume is rebuilt with a
      // generic rounded/faceted profile: wide rounded heel, tall instep and a
      // blunt toe. The sphere remains at the unmodified skeletal ankle; only
      // the continuous upper envelope intersects that anchor directly.
      const centers = rings.map((ring) => mesh.vertices[ring[5]].clone()
        .add(mesh.vertices[ring[6]]).multiplyScalar(.5));
      const soleVector = centers[2].clone().sub(centers[0]);
      const soleForward = wearUnit(soleVector, new THREE.Vector3(0, 0, 1));
      const soleSide = wearUnit(
        side.clone().addScaledVector(soleForward, -side.dot(soleForward)), side);
      let soleUp = wearUnit(soleSide.clone().cross(soleForward), up);
      if (soleUp.dot(up) < 0) soleUp.negate();
      const ankleHeight = Math.max(0.001, ankle.clone().sub(centers[0]).dot(soleUp));
      const ankleLateral = ankle.clone().sub(centers[0]).dot(soleSide);
      const radius = ankleRadius > 0 ? ankleRadius : halfWidth * .72;
      const soleLength = centers[2].distanceTo(centers[0]);
      const ankleFraction = ankle.clone().sub(centers[0]).dot(soleForward) / soleLength;
      // Scale one outward profile rather than carving a joint depression.
      // Broader rear arc keeps a full heel behind the unchanged ankle.
      const crownProfile = fraction => Math.max(.08,
        1 - .75 * ((fraction - .60) / (fraction < .60 ? .95 : .64)) ** 2);
      const crownHeight = Math.min(Math.max(soleLength * .30, halfWidth * 1.65),
        (ankleHeight + radius * .15) / crownProfile(ankleFraction));
      const stations = [
        [0, .85], [.10, .94], [.28, .97], [.48, .99],
        [.66, 1], [.82, .96], [.94, .80], [1, .55],
      ];
      for (const sampleFraction of [ankleFraction, .60]) {
        if (!(sampleFraction > 0 && sampleFraction < 1) ||
            stations.some(s => Math.abs(s[0] - sampleFraction) <= 1e-6)) continue;
        const below = stations.filter(s => s[0] < sampleFraction);
        const above = stations.filter(s => s[0] > sampleFraction);
        const lo = below.length ? below[below.length - 1] : stations[0];
        const hi = above.length ? above[0] : stations[stations.length - 1];
        const t = (sampleFraction - lo[0]) / (hi[0] - lo[0]);
        const widthAt = lo[1] + t * (hi[1] - lo[1]);
        below.push([sampleFraction, widthAt]);
        stations.length = 0;
        stations.push(...below, ...above);
      }
      // Twelve-point rounded cross-section in one consistent perimeter loop:
      // down the left, across the fixed sole, up the right, and over a single
      // broad top facet. Indices 5/6 are the authoritative sole contact pair.
      const section = [
        [-.22, 1], [-.55, .94], [-.82, .78], [-1, .50], [-.94, .20],
        [-.45, 0], [.45, 0], [.94, .20], [1, .50], [.82, .78],
        [.55, .94], [.22, 1],
      ];
      const kneel = (list, t) => {
        const seg = t <= .6 ? 0 : 1;
        const local = t <= .6 ? t / .6 : (t - .6) / .4;
        return list[seg].clone().lerp(list[seg + 1], local);
      };
      const soleLeft = rings.map((ring) => mesh.vertices[ring[5]].clone());
      const soleRight = rings.map((ring) => mesh.vertices[ring[6]].clone());
      const soleFloor = Math.min(...soleLeft.map(p => p.y), ...soleRight.map(p => p.y));
      const displayRings = stations.map(([fraction, widthScale]) => {
        const center = kneel(centers, fraction);
        const ankleAxis = center.clone().addScaledVector(soleSide, ankleLateral);
        const left = kneel(soleLeft, fraction);
        const right = kneel(soleRight, fraction);
        const soleExtent = Math.max(...[left, right].map(point =>
          Math.abs(point.clone().sub(ankleAxis).dot(soleSide))));
        const width = Math.max(halfWidth * widthScale, soleExtent / .9);
        // Continuous convex upper intersects the ankle directly: no socket.
        const top = Math.max(.008, crownHeight * crownProfile(fraction));
        const ring = section.map(([lateral, vertical]) => {
          const transverse = lateral * width;
          const height = vertical * top;
          const point = ankleAxis.clone()
            .addScaledVector(soleSide, transverse)
            .addScaledVector(soleUp, Math.max(0, height));
          // Project onto the existing horizontal sole envelope along its
          // normal, not the shoe's up axis (which can be almost horizontal).
          // Physical contact vertices are restored unchanged below.
          if (soleUp.y > 1e-6) {
            point.y = Math.max(point.y, soleFloor + .05 * radius);
          }
          return wearVertex(mesh, point);
        });
        mesh.vertices[ring[5]] = left;
        mesh.vertices[ring[6]] = right;
        return ring;
      });
      for (let index = 0; index < displayRings.length - 1; index += 1) {
        wearStrip(mesh, displayRings[index], displayRings[index + 1], fill);
      }
      wearCap(mesh, displayRings[0], fill);
      wearCap(mesh, [...displayRings[displayRings.length - 1]].reverse(), fill);
    }

    function wearShoe(mesh, ankle, foot, axes, footScale, fill, knee = null, preferredSide = null, restPitch = null, materialOrientation = null, nativeSideGeometry = null, smooth = false, ankleRadius = 0, physicalOnly = false) {
      if (!ankle || !foot) return null;
      const worldUp = new THREE.Vector3(0, 1, 0);
      const shinAxis = knee && knee.distanceTo(ankle) > 1e-6
        ? knee.clone().sub(ankle).normalize() : null;
      const footVector = foot.clone().sub(ankle);
      const footLength = footVector.length();
      let footForward = footLength > .0001
        ? footVector.multiplyScalar(1 / footLength)
        : wearUnit(axes.forward, new THREE.Vector3(0, 0, 1));
      if (nativeSideGeometry && footLength > .0001) {
        const sideAxis = materialOrientation?.side
          ? new THREE.Vector3(...materialOrientation.side)
          : preferredSide;
        const footSide = sideAxis
          ? wearUnit(sideAxis.clone().addScaledVector(footForward, -sideAxis.dot(footForward)), axes.side)
          : wearUnit(axes.side.clone().addScaledVector(footForward, -axes.side.dot(footForward)), axes.side);
        const shoeUp = wearUnit(footSide.clone().cross(footForward), axes.up);
        const factor = footLength / nativeSideGeometry.ankleToFootJointLengthMeters;
        const heel = nativeSideGeometry.heelFromAnkleLocalMeters.map(value => value * factor);
        const toe = nativeSideGeometry.toeFromAnkleLocalMeters.map(value => value * factor);
        const halfWidth = nativeSideGeometry.footProfile
          ? .5 * nativeSideGeometry.footProfile.widthMeters * factor
          : Math.max(footLength * .26, footScale * .15);
        const height = Math.max(footLength * .28, footScale * .15);
        const profile = nativeSideGeometry.footProfile ? [
          [0, -.05, .68, .55],
          [.60, .12, 1, .72],
          [1, -.25, .80, .35],
        ] : [
          [0, -.05, .78, .55],
          [.36, .12, 1, .72],
          [1, -.25, .76, .35],
        ];
        const heelWorld = ankle.clone()
          .addScaledVector(footForward, heel[0])
          .addScaledVector(footSide, heel[1])
          .addScaledVector(shoeUp, heel[2]);
        const toeWorld = ankle.clone()
          .addScaledVector(footForward, toe[0])
          .addScaledVector(footSide, toe[1])
          .addScaledVector(shoeUp, toe[2]);
        const rings = profile.map(([fraction, upScale, widthScale, heightScale]) => {
          const local = heel.map((value, axis) => value * (1 - fraction) + toe[axis] * fraction);
          const center = ankle.clone()
            .addScaledVector(footForward, local[0])
            .addScaledVector(footSide, local[1])
            .addScaledVector(shoeUp, local[2] + height * (upScale + .60));
          const w = footSide.clone().multiplyScalar(halfWidth * widthScale);
          const h = shoeUp.clone().multiplyScalar(height * heightScale);
          const topW = w.clone().multiplyScalar(.88);
          const corners = [
            center.clone().add(topW).add(h),
            center.clone().addScaledVector(topW, -1).add(h),
            center.clone().addScaledVector(w, -1).addScaledVector(h, -1),
            center.clone().add(w).addScaledVector(h, -1),
          ];
          const ring = [];
          for (let index = 0; index < corners.length; index += 1) {
            ring.push(wearVertex(mesh, corners[index].clone().lerp(corners[(index + corners.length - 1) % corners.length], .30)));
            ring.push(wearVertex(mesh, corners[index].clone().lerp(corners[(index + 1) % corners.length], .30)));
          }
          return ring;
        });
        const displayProfileVersion = wearDisplayFootProfileVersion(
          nativeSideGeometry.footProfile);
        if (!physicalOnly && displayProfileVersion >= 3) {
          if (nativeSideGeometry.footProfile?.version >= 3) {
            wearNativeShoeV3Upper(mesh, rings, ankle, heelWorld, toeWorld,
              footSide, shoeUp, halfWidth, height, ankleRadius);
          }
          const soleVector = toeWorld.clone().sub(heelWorld);
          const soleForward = wearUnit(soleVector, footForward);
          const soleSide = wearUnit(
            footSide.clone().addScaledVector(soleForward, -footSide.dot(soleForward)), footSide);
          let soleUp = wearUnit(soleSide.clone().cross(soleForward), shoeUp);
          if (soleUp.dot(shoeUp) < 0) soleUp.negate();
          const ankleHeight = Math.max(0.001, ankle.clone().sub(heelWorld).dot(soleUp));
          const ankleLateral = ankle.clone().sub(heelWorld).dot(soleSide);
          const rearTip = heelWorld.clone().addScaledVector(soleSide, ankleLateral)
            .addScaledVector(soleUp, ankleHeight * .45);
          const toeTip = toeWorld.clone().addScaledVector(soleSide, ankleLateral)
            .addScaledVector(soleUp, ankleHeight * .11);
          wearFootShellV3(mesh, rings, rearTip, toeTip, ankle, footSide, shoeUp,
            halfWidth, ankleRadius, fill,
            displayProfileVersion >= 4);
          return;
        }
        let physicalRearTip, physicalToeTip;
        if (nativeSideGeometry.footProfile?.version >= 3) {
          // Physical v3 cage: the sole vertices 5/6 stay authoritative; the
          // upper stations and the rounded caps follow the measured sole frame.
          const soleVector = toeWorld.clone().sub(heelWorld);
          const soleForward = wearUnit(soleVector, footForward);
          const soleSide = wearUnit(
            footSide.clone().addScaledVector(soleForward, -footSide.dot(soleForward)), footSide);
          let soleUp = wearUnit(soleSide.clone().cross(soleForward), shoeUp);
          if (soleUp.dot(shoeUp) < 0) soleUp.negate();
          const ankleHeight = Math.max(0.001, ankle.clone().sub(heelWorld).dot(soleUp));
          const ankleLateral = ankle.clone().sub(heelWorld).dot(soleSide);
          wearNativeShoeV3Upper(mesh, rings, ankle, heelWorld, toeWorld,
            footSide, shoeUp, halfWidth, height, ankleRadius);
          physicalRearTip = heelWorld.clone().addScaledVector(soleSide, ankleLateral)
            .addScaledVector(soleUp, ankleHeight * .45);
          physicalToeTip = toeWorld.clone().addScaledVector(soleSide, ankleLateral)
            .addScaledVector(soleUp, ankleHeight * .11);
        } else {
          wearNativeShoeUpper(mesh, rings, footSide, shoeUp, footForward, halfWidth,
            profile.map(entry => entry[2]), height,
            nativeSideGeometry.footProfile?.version >= 2 ? ankle : null);
          const soleCenter = ring => mesh.vertices[ring[5]].clone().add(mesh.vertices[ring[6]]).multiplyScalar(.5);
          physicalRearTip = soleCenter(rings[0]);
          physicalToeTip = soleCenter(rings[rings.length - 1]);
        }
        // Native feet use this exact physical cage for material binding and
        // sole contact. The display shell above is drawn separately and never
        // replaces these 26 vertices / 48 triangles.
        for (let index = 0; index < rings.length - 1; index += 1) wearStrip(mesh, rings[index], rings[index + 1], fill);
        const rearTip = wearVertex(mesh, physicalRearTip);
        const toeTip = wearVertex(mesh, physicalToeTip);
        wearFan(mesh, rearTip, rings[0], fill);
        wearFan(mesh, toeTip, [...rings[rings.length - 1]].reverse(), fill);
        return;
      }
      const hasMaterialOrientation = Array.isArray(materialOrientation?.forward)
        && materialOrientation.forward.length >= 3
        && Array.isArray(materialOrientation?.side)
        && materialOrientation.side.length >= 3;
      if (hasMaterialOrientation) {
        footForward = wearUnit(new THREE.Vector3(...materialOrientation.forward), footForward);
      }
      const shinUp = knee ? knee.clone().sub(ankle) : worldUp;
      const defaultShoeUp = wearUnit(
        shinUp.clone().addScaledVector(footForward, -shinUp.dot(footForward)),
        axes.up
      );
      const fallbackSide = wearUnit(
        axes.side.clone().addScaledVector(footForward, -axes.side.dot(footForward)),
        axes.side
      );
      // Box-ring winding expects side x up to oppose the forward extrusion.
      const materialSide = hasMaterialOrientation
        ? new THREE.Vector3(...materialOrientation.side)
        : preferredSide;
      const footSide = materialSide
        ? wearUnit(materialSide.clone().addScaledVector(footForward, -materialSide.dot(footForward)), fallbackSide)
        : wearUnit(footForward.clone().cross(defaultShoeUp), fallbackSide);
      const calibrated = !hasMaterialOrientation && Number.isFinite(restPitch);
      if (calibrated) footForward.applyAxisAngle(footSide, -restPitch);
      const shoeUp = wearUnit(footSide.clone().cross(footForward), defaultShoeUp);
      const shoeScale = footLength > .0001 ? footLength : footScale * .60;
      // Put only a short heel behind the ankle; most of the shoe extends toward the toes.
      const length = shoeScale * 1.15;
      const halfWidth = Math.max(shoeScale * .26, footScale * .15);
      const height = Math.max(shoeScale * .28, footScale * .15);
      // The ankle-to-forefoot bone slopes down even in a flat stance. A
      // calibrated sole pivots at its material forefoot, not at the ankle.
      const origin = calibrated || hasMaterialOrientation
        ? foot.clone().addScaledVector(footForward, -length)
        : ankle.clone().addScaledVector(footForward, -shoeScale * .08);
      const profile = [
        [0, -.05, .78, .55],
        [.36, .12, 1.00, .72],
        [1.00, -.25, .76, .35],
      ];
      const rings = profile.map(([forwardScale, upScale, widthScale, heightScale]) => {
        // Offset only the mesh; keep the animated foot joint unchanged.
        const center = origin.clone()
          .addScaledVector(footForward, length * forwardScale)
          .addScaledVector(shoeUp, height * (upScale + .60));
        return wearDirectionalRing(
          mesh, center, footSide, shoeUp,
          halfWidth * widthScale, height * heightScale, height * heightScale, null, .30, 1, false, .88
        );
      });
      wearShoeUpper(mesh, rings, footSide, shoeUp, halfWidth, height);
      if (smooth) {
        wearShoeLowerBand(mesh, rings, fill);
        wearShoeTopBand(mesh, rings, fill);
        wearFootShell(mesh, rings, footSide, shoeUp, footForward, halfWidth, fill, ankle, ankleRadius, shinAxis);
        return;
      }
      for (let index = 0; index < rings.length - 1; index += 1) {
        wearStrip(mesh, rings[index], rings[index + 1], fill);
      }
      const capCenter = ring => mesh.vertices[ring[0]].clone()
        .add(mesh.vertices[ring[3]]).add(mesh.vertices[ring[4]])
        .add(mesh.vertices[ring[7]]).multiplyScalar(.25);
      const rearTip = wearVertex(mesh, capCenter(rings[0])
        .addScaledVector(footForward, -height * .20));
      const toeRing = rings[rings.length - 1];
      const toeTip = wearVertex(mesh, capCenter(toeRing)
        .addScaledVector(footForward, height * .20));
      wearFan(mesh, rearTip, rings[0], fill);
      wearFan(mesh, toeTip, [...toeRing].reverse(), fill);
    }

    function wearTriangleCapsuleDistance(a, b, c, start, end) {
      // Segment/triangle distance: endpoints, three edge pairs, and a
      // segment piercing the face interior. Vertex tests alone miss the last
      // two cases. Ray queries are clipped to the finite capsule axis.
      const triangle = new THREE.Triangle(a, b, c);
      const closest = new THREE.Vector3();
      let distance = Math.min(
        triangle.closestPointToPoint(start, closest).distanceTo(start),
        triangle.closestPointToPoint(end, closest).distanceTo(end));
      const axis = end.clone().sub(start);
      const length = axis.length();
      if (length > 0) {
        const ray = new THREE.Ray(start, axis.multiplyScalar(1 / length));
        const hit = ray.intersectTriangle(a, b, c, false, new THREE.Vector3());
        if (hit && hit.distanceTo(start) <= length) return 0;
        const onRay = new THREE.Vector3(), onEdge = new THREE.Vector3();
        for (const [first, last] of [[a, b], [b, c], [c, a]]) {
          const squared = ray.distanceSqToSegment(first, last, onRay, onEdge);
          if (onRay.distanceTo(start) <= length) {
            distance = Math.min(distance, Math.sqrt(Math.max(0, squared)));
          }
        }
      }
      return distance;
    }

    function wearConvexSurfaceContains(vertices, faces, points) {
      const finite = v => v && v.toArray().every(Number.isFinite);
      if (!Array.isArray(vertices) || vertices.length < 4 || !vertices.every(finite)
          || !Array.isArray(faces) || !faces.length || !points.every(finite))
        throw new Error("Invalid closed convex surface");
      const triangles = [];
      for (const face of faces) {
        if (!Array.isArray(face) || face.length < 3 || face.some(i =>
          !Number.isInteger(i) || i < 0 || i >= vertices.length))
          throw new Error("Invalid containment topology");
        for (let i = 1; i < face.length - 1; i++)
          triangles.push([face[0], face[i], face[i+1]]);
      }
      const edges = new Map(), used = new Set();
      for (const [a,b,c] of triangles) {
        [a,b,c].forEach(i => used.add(i));
        for (const [x,y] of [[a,b],[b,c],[c,a]]) {
          const key = `${Math.min(x,y)}:${Math.max(x,y)}`;
          edges.set(key, (edges.get(key) ?? 0) + 1);
        }
      }
      if ([...edges.values()].some(n => n !== 2) || used.size !== vertices.length)
        throw new Error("Containment requires a closed indexed surface");
      const center = vertices.reduce((sum,v) => sum.add(v), new THREE.Vector3())
        .multiplyScalar(1 / vertices.length);
      const size = new THREE.Box3().setFromPoints(vertices).getSize(new THREE.Vector3());
      const tolerance = 1e-10 * Math.max(1, size.x, size.y, size.z);
      const inside = points.map(() => true);
      for (const triangle of triangles) {
        const [a,b,c] = triangle.map(i => vertices[i]);
        const normal = b.clone().sub(a).cross(c.clone().sub(a));
        if (normal.lengthSq() === 0) throw new Error("Degenerate containment face");
        normal.normalize();
        const toward = center.clone().sub(a).dot(normal);
        if (Math.abs(toward) <= tolerance) throw new Error("No strict containment interior");
        if (toward > 0) normal.negate();
        if (vertices.some(v => v.clone().sub(a).dot(normal) > tolerance))
          throw new Error("Containment surface is not convex");
        points.forEach((v,i) => { inside[i] &&= v.clone().sub(a).dot(normal) <= tolerance; });
      }
      return inside;
    }

    function wearContactOverlapAllowed(shared, handName, primitiveIndex) {
      const grasp = shared?.inferredGrasp;
      if (grasp?.contactMeshOverlapAllowed !== true) return false;
      const primitive = shared.solidGeometry?.capsules?.[primitiveIndex];
      if (!primitive) return false;
      return Object.entries(grasp.contacts ?? {}).some(([name, contact]) => {
        return `${contact.side}_hand` === handName && !!shared.localContacts?.[name];
      });
    }

    function wearHandSolidEvidence(mesh, capsules, shared = null) {
      let maximumPenetration = 0;
      let witness = null;
      let maximumSurfacePenetration = 0;
      let surfaceWitness = null;
      let surfaceChecks = 0;
      let containmentEstablished = true;
      let containmentWitness = null;
      let maximumUnpermittedPenetration = 0;
      const penetrationLocations = [];
      let nonexemptPairCount = 0;
      let invalidGeometry = !Array.isArray(capsules) || !capsules.length
        || !(mesh.handContactVolumes?.length);
      const finitePoint = point => point && [point.x, point.y, point.z].every(Number.isFinite);
      if (invalidGeometry || capsules.some(capsule =>
        !finitePoint(capsule.start) || !finitePoint(capsule.end)
        || !Number.isFinite(capsule.radius) || capsule.radius <= 0)) {
        return { passed: false, status: "unresolved", reason: "invalid or missing collision geometry",
          completeNonpenetrationEstablished: false };
      }
      for (const hand of mesh.handContactVolumes ?? []) {
        nonexemptPairCount += capsules.filter((_,i) =>
          !wearContactOverlapAllowed(shared, hand.name, i)).length;
        if (!hand.vertices?.length || !hand.vertices.every(finitePoint) || !hand.faces?.length) {
          invalidGeometry = true;
          containmentEstablished = false;
          continue;
        }
        try {
          const inside = wearConvexSurfaceContains(hand.vertices, hand.faces,
            capsules.flatMap(capsule => [capsule.start, capsule.end]));
          inside.forEach((value,i) => {
            if (value) {
              const primitiveIndex = Math.floor(i/2);
              containmentWitness = {hand: hand.name, primitiveIndex, axisEndpoint: i%2};
              if (!wearContactOverlapAllowed(shared, hand.name, primitiveIndex))
                maximumUnpermittedPenetration = Math.max(
                  maximumUnpermittedPenetration, capsules[primitiveIndex].radius);
            }
          });
        } catch (_) {
          // Open or nonconvex geometry is not replaced with a convex hull.
          containmentEstablished = false;
        }
        for (const [vertexIndex, vertex] of hand.vertices.entries()) {
          for (const [primitiveIndex, capsule] of capsules.entries()) {
            const axis = capsule.end.clone().sub(capsule.start);
            const lengthSquared = axis.lengthSq();
            const t = lengthSquared > 0
              ? Math.max(0, Math.min(1, vertex.clone().sub(capsule.start).dot(axis) / lengthSquared)) : 0;
            const distance = vertex.distanceTo(capsule.start.clone().addScaledVector(axis, t));
            const penetration = capsule.radius - distance;
            if (penetration > maximumPenetration) {
              maximumPenetration = penetration;
              witness = { hand: hand.name, vertexIndex, primitiveIndex, point: vertex.toArray() };
            }
          }
        }
        for (const [faceIndex, face] of hand.faces.entries()) {
          // Match the face fan emitted by updateWearExactMesh.
          if (!Array.isArray(face) || face.length < 3 || face.some(index =>
            !Number.isInteger(index) || index < 0 || index >= hand.vertices.length)) {
            invalidGeometry = true;
            continue;
          }
          for (let corner = 1; corner < face.length - 1; corner++) {
            const [a, b, c] = [face[0], face[corner], face[corner + 1]].map(i => hand.vertices[i]);
            if (b.clone().sub(a).cross(c.clone().sub(a)).lengthSq() === 0) {
              invalidGeometry = true;
              continue;
            }
            for (const [primitiveIndex, capsule] of capsules.entries()) {
              const distance = wearTriangleCapsuleDistance(a, b, c, capsule.start, capsule.end);
              surfaceChecks++;
              if (!Number.isFinite(distance)) {
                invalidGeometry = true;
                continue;
              }
              const penetration = capsule.radius - distance;
              if (penetration > 0) {
                const allowed = wearContactOverlapAllowed(shared, hand.name, primitiveIndex);
                if (!allowed) maximumUnpermittedPenetration = Math.max(
                  maximumUnpermittedPenetration, penetration);
                penetrationLocations.push({hand: hand.name, primitiveIndex, faceIndex,
                  triangleCorner: corner, penetration, authorizedContactOverlap: allowed});
              }
              if (penetration > maximumSurfacePenetration) {
                maximumSurfacePenetration = penetration;
                surfaceWitness = { hand: hand.name, faceIndex, triangleCorner: corner, primitiveIndex };
              }
            }
          }
        }
      }
      return {
        passed: nonexemptPairCount === 0 && !invalidGeometry,
        status: nonexemptPairCount === 0 && !invalidGeometry
          ? "authorized_contact_overlap"
          : maximumUnpermittedPenetration > 0 ? "penetration_witness" : "unresolved",
        maximumVertexPenetration: maximumPenetration, witness,
        maximumSurfacePenetration, surfaceWitness, surfaceChecks, invalidGeometry,
        containmentEstablished, containmentWitness,
        maximumUnpermittedPenetration, penetrationLocations,
        nonexemptPairCount,
        continuousTimeEstablished: nonexemptPairCount === 0 && !invalidGeometry,
        continuousTimeScope: "non_exempt_hand_object_pairs_only",
        requiresVisibleGraspReview: true,
        collisionGeometry: "analytic_capsule_envelope",
        reason: "sampled containment does not prove contact topology or continuous-time safety",
        geometryProvenance: "inferred_render_surface", measuredFingerContacts: false,
        completeNonpenetrationEstablished: false,
      };
    }

    function wearDisplayJointPositions(joints, shoulderWidth, axes = wearAxes(joints)) {
      // This mapping is part of the geometry contract, not the serialized rig.
      // Equipment validators must not confuse these centers with rig anchors.
      const offset = wearUnit(
        joints.left_shoulder.clone().sub(joints.right_shoulder), axes.side.clone().negate()
      ).multiplyScalar(shoulderWidth * .075);
      const display = { ...joints };
      for (const [side, sign] of [["left", 1], ["right", -1]]) {
        for (const jointName of ["shoulder", "elbow", "wrist", "hand"]) {
          const name = `${side}_${jointName}`;
          if (display[name]) display[name] = display[name].clone().addScaledVector(offset, sign);
        }
      }
      return display;
    }

    function wearBuildHumanoid(joints, preferredLimbSides = null, preferredBodyAxes = null, footRestPitches = {}, shoeOrientation = {}, nativeFootGeometry = (typeof activeNativeFootGeometry === "undefined" ? null : activeNativeFootGeometry)) {
      if (!wearStableBodyProportions) {
        // Standalone consumers (Node anatomy tests, offline tools) may build a
        // single frame without the preview's clip binding. Bind this frame so
        // stable proportions and limb lengths are defined for that build.
        const arrays = Object.fromEntries(Object.entries(joints).map(([name, value]) =>
          [name, [value.x, value.y, value.z]]));
        wearBindClipDimensions([{ joints: arrays }]);
      }
      const required = [
        "pelvis", "neck", "head", "left_hip", "right_hip",
        "left_shoulder", "right_shoulder",
      ];
      if (required.some((name) => !joints[name])) return null;
      const primary = "primary";
      const joint = "joint";
      const mesh = wearMeshData();
      const axes = preferredBodyAxes ?? wearAxes(joints);
      const limbSides = wearLimbSides(joints, axes, preferredLimbSides);
      const hipCenter = joints.left_hip.clone().lerp(joints.right_hip, .5);
      const hipWidth = wearStableBodyProportions.hipWidth;
      const shoulderWidth = wearStableBodyProportions.shoulderWidth;
      const stableSegmentLength = (startName, endName) => {
        if (!joints[startName] || !joints[endName]) return 0;
        const key = `${startName}->${endName}`;
        return wearStableSegmentLengths.get(key)
          ?? joints[startName].distanceTo(joints[endName]);
      };
      // Widen the display rig without stretching the arm bones or changing saved joints.
      joints = wearDisplayJointPositions(joints, shoulderWidth, axes);
      const displayShoulderWidth = shoulderWidth * 1.15;
      const displayHipWidth = Math.max(hipWidth * 1.25, displayShoulderWidth * .56);
      const pelvisDepth = Math.max(hipWidth * .36, shoulderWidth * .18);
      const pelvisWidth = Math.max(displayHipWidth * 1.08, shoulderWidth * .64);
      const footScale = Math.max(hipWidth * .98, shoulderWidth * .58);
      const torsoVector = joints.neck.clone().sub(hipCenter);
      const torsoLength = torsoVector.length();
      const torsoUp = wearUnit(torsoVector, axes.up);
      const sourceWaist = joints.spine1
        ?? hipCenter.clone().addScaledVector(torsoUp, torsoLength * .40);
      const sourceChest = joints.spine2 ?? sourceWaist.clone().lerp(joints.neck, .45);
      const sourceUpperSpine = joints.spine3 ?? sourceChest.clone().lerp(joints.neck, .35);
      // Fair the surface centerline once; keep saved joints and its hip/neck endpoints intact.
      const waist = sourceWaist.clone().lerp(hipCenter.clone().lerp(sourceChest, .5), .5);
      const chest = sourceChest.clone().lerp(sourceWaist.clone().lerp(sourceUpperSpine, .5), .5);
      const upperSpine = sourceUpperSpine.clone().lerp(sourceChest.clone().lerp(joints.neck, .5), .5);
      const shoulderCenter = joints.left_shoulder.clone().lerp(joints.right_shoulder, .5);
      // Anatomical left minus right makes side x up point anterior on the SMPL rig.
      const shoulderSpan = joints.left_shoulder.clone().sub(joints.right_shoulder);
      const shoulderSide = wearUnit(shoulderSpan, axes.side.clone().negate());
      const shoulderUp = wearUnit(
        joints.neck.clone().sub(sourceUpperSpine).addScaledVector(
          shoulderSide, -joints.neck.clone().sub(sourceUpperSpine).dot(shoulderSide)
        ), torsoUp
      );
      const shoulderAxes = {
        side: shoulderSide,
        up: shoulderUp,
        forward: wearUnit(shoulderSide.clone().cross(shoulderUp), axes.forward.clone().negate()),
      };
      // The cap must fit inside the upper arm's smaller cross-section dimension.
      const shoulderCapRadius = side =>
        stableSegmentLength(`${side}_shoulder`, `${side}_elbow`) * .30 * .44 * .90;
      const ankleCapRadius = side =>
        wearAnkleJointCapRadius(stableSegmentLength(`${side}_knee`, `${side}_ankle`) * .165);
      // Keep the torso socket height independent of the visible joint cap size.
      const shoulderRadius = (stableSegmentLength("left_shoulder", "left_elbow")
        + stableSegmentLength("right_shoulder", "right_elbow")) * .5 * .30 * .44;
      // Enclose the inner shoulder cap up to its upper hemisphere, as limb
      // segments enclose their joint caps. This is the start of the neck taper.
      const upperChest = shoulderCenter.clone().addScaledVector(shoulderUp, shoulderRadius * .35);
      // Shoulder centers are offset from the spine; they must not set the neck's direction.
      const neckLength = Math.min(shoulderWidth * .10,
        Math.max(joints.neck.clone().sub(upperChest).dot(shoulderUp) * .55, shoulderWidth * .05));
      const upperTransitionCenter = joints.neck.clone().addScaledVector(shoulderUp, -neckLength);
      const pelvisUp = wearUnit(waist.clone().sub(hipCenter), torsoUp);
      const hipSide = joints.left_hip.clone().sub(joints.right_hip);
      const pelvisSide = wearUnit(
        hipSide.addScaledVector(pelvisUp, -hipSide.dot(pelvisUp)),
        axes.side.clone().negate()
      );
      const pelvisAxes = {
        side: pelvisSide,
        up: pelvisUp,
        forward: wearUnit(pelvisSide.clone().cross(pelvisUp), axes.forward.clone().negate()),
      };
      let previousRingAxes = pelvisAxes;
      const waistAxes = wearAlignRingAxes(
        previousRingAxes,
        wearSpineRingAxes(hipCenter, waist, chest, previousRingAxes)
      );
      previousRingAxes = waistAxes;
      const chestAxes = wearAlignRingAxes(
        previousRingAxes,
        wearSpineRingAxes(waist, chest, upperSpine, previousRingAxes)
      );
      previousRingAxes = chestAxes;
      const upperSpineAxes = wearAlignRingAxes(
        previousRingAxes,
        wearSpineRingAxes(chest, upperSpine, upperChest, previousRingAxes)
      );
      const upperChestAxes = wearAlignRingAxes(previousRingAxes, shoulderAxes);
      previousRingAxes = upperChestAxes;
      const upperTransitionAxes = upperChestAxes;
      // Ribcage fullness peaks at spine3 (upper back), not spine2 (lower ribs).
      const scapularBackDepth = shoulderWidth * .255;
      const chestBackDepth = scapularBackDepth * .88;
      const upperChestBackDepth = scapularBackDepth * .86;
      const waistBackDepth = shoulderWidth * .1752;
      const waistResolvedBackDepth = waistBackDepth;
      // Lumbar lordosis: the waist center rides slightly forward of the spine
      // line while the chest carries the deep pec shelf in front.
      const waistRing = wearDirectionalRing(
        mesh,
        waist.clone().addScaledVector(waistAxes.forward, shoulderWidth * .012),
        waistAxes.side, waistAxes.forward,
        displayShoulderWidth * .295, shoulderWidth * .165, waistResolvedBackDepth, null, .38, 1, true
      );
      // Center the upper torso envelope beneath the neck, independent of shoulder joint depth.
      const upperChestSurfaceCenter = upperChest.clone().addScaledVector(upperChestAxes.forward,
        joints.neck.clone().sub(upperChest).dot(upperChestAxes.forward)
        - (shoulderWidth * .24 - upperChestBackDepth) * .495);
      const chestRings = [
        waistRing,
        wearDirectionalRing(
          mesh,
          chest.clone().addScaledVector(chestAxes.forward, shoulderWidth * .02),
          chestAxes.side, chestAxes.forward,
          displayShoulderWidth * .38, shoulderWidth * .21, chestBackDepth, null, .38, 1.07, true
        ),
        wearDirectionalRing(
          mesh, upperChestSurfaceCenter, upperChestAxes.side, upperChestAxes.forward,
          Math.max(joints.left_shoulder.distanceTo(joints.right_shoulder) * .5
            - (shoulderCapRadius("left") + shoulderCapRadius("right")) * .30, .001),
          shoulderWidth * .24, upperChestBackDepth, null, .38, 1, true
        ),
      ];
      // Follow the upper spine instead of bridging its curvature with surface interpolation.
      const upperBackRing = wearDirectionalRing(
        mesh, upperSpine, upperSpineAxes.side, upperSpineAxes.forward,
        displayShoulderWidth * .44, shoulderWidth * .26,
        scapularBackDepth, null, .38, 1, true
      );
      chestRings.splice(2, 0, upperBackRing);
      // Socket collar: a rounded ring on the shoulder cap's lower slope. It
      // spreads the lateral step from the scapular contour into the pinned
      // socket over two strips, so the upper-back/shoulder junction turns in
      // two small steps instead of one sharp flange. The socket corners are
      // left pinned to the actual shoulder joints (unchanged embed).
      const socketCollarRing = upperBackRing.map((index, i) => {
        const contour = mesh.vertices[chestRings[chestRings.length - 1][i]];
        const mid = mesh.vertices[index].clone().lerp(contour, .5);
        if (i !== 0 && i !== 3 && i !== 4 && i !== 7) return wearVertex(mesh, mid);
        const side = (i === 0 || i === 7) ? "left" : "right";
        return wearVertex(mesh, joints[`${side}_shoulder`].clone()
          .add(mid.clone().sub(joints[`${side}_shoulder`]).setLength(shoulderCapRadius(side) * .60)));
      });
      chestRings.splice(chestRings.length - 1, 0, socketCollarRing);
      const upperTransitionRing = wearDirectionalRing(
        mesh, upperTransitionCenter, upperTransitionAxes.side, upperTransitionAxes.forward,
        shoulderWidth * .12, shoulderWidth * .09, shoulderWidth * .09, null, .38
      );
      // Continue the upper chest directly into the neck. A second full-width
      // shoulder rim would create a flat shelf beneath the trapezius surface.
      const shoulderRing = chestRings[chestRings.length - 1];
      // Socket edges follow the actual shoulder centers, including asymmetric poses.
      for (const corner of [0, 3, 4, 7]) {
        const positiveSide = corner === 0 || corner === 7;
        const side = positiveSide ? "left" : "right";
        const radius = shoulderCapRadius(side);
        mesh.vertices[shoulderRing[corner]] = joints[`${side}_shoulder`].clone()
          .addScaledVector(upperChestAxes.side, (positiveSide ? -1 : 1) * radius * .45)
          .addScaledVector(upperChestAxes.forward, (corner < 4 ? 1 : -1) * radius * .40)
          .addScaledVector(upperChestAxes.up, radius * .25);
      }
      // Raise the medial traps and add posterior fullness in the local shoulder frame.
      const trapeziusRing = shoulderRing.map((lowerIndex, index) => {
        const lower = mesh.vertices[lowerIndex];
        const upper = mesh.vertices[upperTransitionRing[index]];
        const rise = Math.max(upper.clone().sub(lower).dot(shoulderUp), 0);
        const control = lower.clone().lerp(upper, .5)
          .addScaledVector(shoulderUp, Math.max(rise * .35, shoulderWidth * .05))
          .addScaledVector(upperChestAxes.forward, index >= 4 ? -shoulderWidth * .025 : 0);
        return wearVertex(mesh, lower.clone().lerp(control, .5).lerp(control.clone().lerp(upper, .5), .5));
      });
      const neckLowerCenter = upperTransitionCenter;
      const neckLowerRing = upperTransitionRing;
      const neckMidLerp = .55;
      const neckMid = neckLowerCenter.clone().lerp(joints.neck, neckMidLerp);
      const neckMidAxes = wearAlignRingAxes(
        previousRingAxes,
        wearSpineRingAxes(neckLowerCenter, neckMid, joints.neck, shoulderAxes)
      );
      previousRingAxes = neckMidAxes;
      const neckUpperCenter = joints.neck.clone();
      const neckMidHalfWidth = shoulderWidth * .115;
      const neckUpperHalfWidth = shoulderWidth * .10;
      const neckMidRing = wearDirectionalRing(
        mesh, neckMid, neckMidAxes.side, neckMidAxes.forward,
        neckMidHalfWidth, shoulderWidth * .085,
        shoulderWidth * .085, null, .38
      );
      const neckUpperRing = wearDirectionalRing(
        mesh, neckUpperCenter, neckMidAxes.side, neckMidAxes.forward,
        neckUpperHalfWidth, shoulderWidth * .075,
        shoulderWidth * .075, null, .38
      );

      const displayHead = wearNeutralHeadPitchJoint(joints.neck, joints.head,
        joints.spine3 ?? joints.spine2, shoulderSide);
      const neckMidPoint = joints.neck.clone().lerp(displayHead, .5);
      const headAxes = wearAlignRingAxes(
        previousRingAxes,
        wearSpineRingAxes(joints.neck, neckMidPoint, displayHead, shoulderAxes)
      );

      const hipCapRadius = Math.max(
        stableSegmentLength("left_hip", "left_knee"),
        stableSegmentLength("right_hip", "right_knee")
      ) * .27 * .46 * .90;
      const socketHalfWidth = Math.max(displayHipWidth * .50, joints.left_hip.distanceTo(joints.right_hip) * .50 + hipCapRadius * .95);
      const pelvisMid = hipCenter.clone().lerp(waist, .38);
      const pelvisBottom = hipCenter.clone().addScaledVector(pelvisAxes.up, -hipCapRadius * .50);
      // Bridge the pelvis to the faired waist midway between those rings so the
      // lower-back silhouette turns smoothly instead of forming a sharp lumbar corner.
      const pelvisJunction = pelvisMid.clone().lerp(waist, .52);
      const pelvisBackDepth = { value: 0 };
      const pelvisBottomRing = wearTorsoRing(
        mesh,
        pelvisBottom.clone().addScaledVector(pelvisAxes.forward, -pelvisWidth * .015),
        pelvisAxes.side, pelvisAxes.forward, socketHalfWidth * .40, pelvisDepth * .65,
        1.0, .42, .44, 1.08, .14, .56, pelvisBackDepth, 1.0, null, null, .44
      );
      // Extend the triangular rim over the sockets instead of adding separate hip domes.
      for (const corner of [0, 3, 4, 7]) {
        const index = pelvisBottomRing[corner];
        const point = mesh.vertices[index];
        const offset = point.clone().sub(hipCenter);
        const socketExtent = joints.left_hip.distanceTo(joints.right_hip) * .5 + hipCapRadius * .65;
        point.addScaledVector(pelvisAxes.side,
          Math.sign(offset.dot(pelvisAxes.side)) * socketExtent - offset.dot(pelvisAxes.side));
        point.addScaledVector(pelvisAxes.up, hipCapRadius * .25 - offset.dot(pelvisAxes.up));
      }
      const pelvisMidRing = wearTorsoRing(
        mesh,
        pelvisMid.clone().addScaledVector(pelvisAxes.forward, -pelvisWidth * .025),
        pelvisAxes.side, pelvisAxes.forward, socketHalfWidth, Math.max(pelvisDepth * 1.25, hipCapRadius * 1.4),
        1.0, .40, .48, 1.14, .12, .54, pelvisBackDepth, 1.0, null, null, .38
      );
      const pelvisJunctionRing = wearDirectionalRing(
        mesh, pelvisJunction, pelvisAxes.side, pelvisAxes.forward,
        displayShoulderWidth * .297, shoulderWidth * .155, waistBackDepth * .95, null, .38
      );
      const pelvisRings = [pelvisJunctionRing, pelvisMidRing, pelvisBottomRing];
      // A convex basin rounds the underside and leaves the hip caps exposed below the sockets.
      const underside = wearVertex(mesh, pelvisBottom.clone()
        .addScaledVector(pelvisAxes.up, -hipCapRadius * .30)
        .addScaledVector(pelvisAxes.forward, -pelvisWidth * .015));
      wearFan(mesh, underside, pelvisBottomRing, primary);
      wearSmoothTorsoTube(mesh, [
        pelvisRings[2], pelvisRings[1], pelvisRings[0], ...chestRings,
        trapeziusRing, upperTransitionRing, neckMidRing, neckUpperRing,
      ], primary, 9);

      const segmentWidth = (startName, endName, scale) =>
        stableSegmentLength(startName, endName) * scale;
      wearSphere(mesh, joints.left_hip, pelvisAxes, segmentWidth("left_hip", "left_knee", .27) * .46 * .90, joint);
      wearSphere(mesh, joints.right_hip, pelvisAxes, segmentWidth("right_hip", "right_knee", .27) * .46 * .90, joint);
      for (const side of ["left", "right"]) {
        wearSphere(mesh, joints[`${side}_shoulder`], upperChestAxes, shoulderCapRadius(side), joint);
      }

      const headHeightAtJoint = stableSegmentLength("neck", "head");
      if (headHeightAtJoint > .0001) {
        const headHeight = Math.max(headHeightAtJoint * 1.65, shoulderWidth * .45);
        const headWidth = Math.max(headHeightAtJoint * 1.08, shoulderWidth * .37);
        const headDepth = headWidth * .82;
        const base = joints.neck.clone().addScaledVector(headAxes.up, headHeight * .02);
        const rings = [neckUpperRing];
        for (const [height, width, depth] of [
          [.20, .40, .42], [.52, .52, .52], [.82, .44, .44], [1, .22, .22],
        ]) {
          rings.push(wearDirectionalRing(
            mesh, base.clone().addScaledVector(headAxes.up, headHeight * height),
            headAxes.side, headAxes.forward, headWidth * width,
            headDepth * depth, headDepth * depth, null, .30
          ));
        }
        for (let index = 0; index < rings.length - 1; index += 1) {
          wearStrip(mesh, rings[index], rings[index + 1], primary);
        }
        wearCap(mesh, [...rings[rings.length - 1]].reverse(), primary);
      }

      for (const [
        startName, endName, startWidth, endWidth, depthScale,
        muscleBulgeScale, muscleBulgePosition,
      ] of wearLimbs) {
        if (!joints[startName] || !joints[endName]) continue;
        const segmentLength = stableSegmentLength(startName, endName);
        const scaledStartWidth = segmentLength * startWidth;
        const scaledEndWidth = segmentLength * endWidth;
        wearSegment(
          mesh, joints[startName], joints[endName], axes,
          scaledStartWidth, scaledEndWidth, depthScale, primary,
          wearClearance(startName, scaledStartWidth),
          // Expose the upper ankle ball, retaining 0.30r shin overlap.
          endName.endsWith("_ankle")
            ? ankleCapRadius(endName.split("_")[0]) * .70
            : wearClearance(endName, scaledEndWidth),
          limbSides.get(`${startName}->${endName}`),
          muscleBulgeScale,
          muscleBulgePosition
        );
      }
      const addHand = (wristName, handName, elbowName) => {
        const wrist = joints[wristName];
        const hand = joints[handName];
        if (!wrist || !hand) return;
        const handLength = stableSegmentLength(wristName, handName);
        const wristWidth = Math.max(
          segmentWidth(elbowName, wristName, .17) * .90,
          handLength * .42
        );
        const palmWidth = Math.max(wristWidth * 1.10, handLength * .50);
        const firstHandVertex = mesh.vertices.length;
        const firstHandFace = mesh.faces.length;
        wearSegment(
          mesh, wrist, hand, axes,
          wristWidth, palmWidth * .65, .36, primary,
          wearClearance(wristName, wristWidth), 0,
          preferredLimbSides?.get(`${wristName}->${handName}`) ?? null,
          1.12, .58, true
        );
        mesh.handContactVolumes ??= [];
        mesh.handContactVolumes.push({
          name: handName, provenance: "inferred_render_surface",
          measuredFingerContacts: false,
          vertices: mesh.vertices.slice(firstHandVertex),
          faces: mesh.faces.slice(firstHandFace).map(face =>
            face.indices.map(index => index - firstHandVertex)),
        });
      };
      addHand("left_wrist", "left_hand", "left_elbow");
      addHand("right_wrist", "right_hand", "right_elbow");
      wearShoe(mesh, joints.left_ankle, joints.left_foot, axes, footScale, primary,
        joints.left_knee, limbSides.get("left_ankle->left_foot"), footRestPitches.left ?? null, shoeOrientation.left ?? null,
        nativeFootGeometry?.sides?.left ?? null, Boolean(nativeFootGeometry?.sides?.left), ankleCapRadius("left"));
      wearShoe(mesh, joints.right_ankle, joints.right_foot, axes, footScale, primary,
        joints.right_knee, limbSides.get("right_ankle->right_foot"), footRestPitches.right ?? null, shoeOrientation.right ?? null,
        nativeFootGeometry?.sides?.right ?? null, Boolean(nativeFootGeometry?.sides?.right), ankleCapRadius("right"));
      if (joints.left_elbow) wearSphere(mesh, joints.left_elbow, axes, Math.max(
        segmentWidth("left_shoulder", "left_elbow", .225),
        segmentWidth("left_elbow", "left_wrist", .235)
      ) * .40, joint);
      if (joints.right_elbow) wearSphere(mesh, joints.right_elbow, axes, Math.max(
        segmentWidth("right_shoulder", "right_elbow", .225),
        segmentWidth("right_elbow", "right_wrist", .235)
      ) * .40, joint);
      if (joints.left_wrist) wearSphere(
        mesh, joints.left_wrist, axes,
        segmentWidth("left_elbow", "left_wrist", .17) * .30,
        joint
      );
      if (joints.right_wrist) wearSphere(
        mesh, joints.right_wrist, axes,
        segmentWidth("right_elbow", "right_wrist", .17) * .30,
        joint
      );
      if (joints.left_knee) wearSphere(mesh, joints.left_knee, axes, Math.max(
        segmentWidth("left_hip", "left_knee", .215),
        segmentWidth("left_knee", "left_ankle", .225)
      ) * .40, joint);
      if (joints.right_knee) wearSphere(mesh, joints.right_knee, axes, Math.max(
        segmentWidth("right_hip", "right_knee", .215),
        segmentWidth("right_knee", "right_ankle", .225)
      ) * .40, joint);
      if (joints.left_ankle) wearAnkleBall(
        mesh,
        joints.left_ankle,
        axes,
        wearAnkleJointCapRadius(segmentWidth("left_knee", "left_ankle", .165)),
        joint
      );
      if (joints.right_ankle) wearAnkleBall(
        mesh,
        joints.right_ankle,
        axes,
        wearAnkleJointCapRadius(segmentWidth("right_knee", "right_ankle", .165)),
        joint
      );
      return mesh;
    }

    function wearColor(hex, lightLevel) {
      const value = Number.parseInt(hex.replace("#", ""), 16);
      return new THREE.Color().setRGB(
        ((value >> 16) & 255) / 255,
        ((value >> 8) & 255) / 255,
        (value & 255) / 255,
        THREE.SRGBColorSpace
      ).multiplyScalar(lightLevel);
    }

    function wearApplyExportedSoleSides(frame, sides) {
      for (const side of ["left", "right"]) {
        const key = `${side}_ankle->${side}_foot`;
        const exported = frame.boneSides?.[key];
        if (exported) sides.set(key, new THREE.Vector3(...exported));
      }
    }

    function wearApplyInferredGraspSides(joints, sides, grasp) {
      if (!grasp) return;
      if (grasp.version !== 1 || grasp.provenance !== "inferred"
          || grasp.measuredFingerContacts !== false
          || grasp.orientationModel !== "arm_bend_plane_v1")
        throw new Error("Unsupported inferred hand orientation");
      for (const side of ["left", "right"]) {
        const shoulder = joints[`${side}_shoulder`], elbow = joints[`${side}_elbow`];
        const wrist = joints[`${side}_wrist`], hand = joints[`${side}_hand`];
        if (![shoulder, elbow, wrist, hand].every(v => v && v.toArray().every(Number.isFinite)))
          throw new Error("Invalid inferred hand kinematics");
        const direction = hand.clone().sub(wrist);
        if (direction.length() <= .0001) throw new Error("Degenerate inferred hand direction");
        direction.normalize();
        const lateral = elbow.clone().sub(shoulder).cross(wrist.clone().sub(elbow));
        lateral.addScaledVector(direction, -lateral.dot(direction));
        if (lateral.length() <= .0001) throw new Error("Unresolved inferred hand bend plane");
        sides.set(`${side}_wrist->${side}_hand`, lateral.normalize());
      }
    }

    function wearGraspContactPoints(mesh, grasp) {
      const points = {};
      for (const [name, contact] of Object.entries(grasp.contacts ?? {})) {
        const surface = mesh.handContactVolumes?.find(hand => hand.name === `${contact.side}_hand`);
        const triangles = surface?.faces.flatMap(face =>
          face.slice(1, -1).map((_, i) => [face[0], face[i+1], face[i+2]]));
        const weights = contact.barycentric;
        if (!surface || !Number.isInteger(contact.triangle)
            || contact.triangle < 0 || contact.triangle >= triangles.length
            || !Array.isArray(weights) || weights.length !== 3
            || !weights.every(w => Number.isFinite(w) && w >= 0)
            || Math.abs(weights.reduce((a,b) => a+b, 0)-1) > 1e-12)
          throw new Error("Invalid fixed barycentric grasp contact");
        const point = new THREE.Vector3();
        triangles[contact.triangle].forEach((index, i) =>
          point.addScaledVector(surface.vertices[index], weights[i]));
        points[name] = point;
      }
      return points;
    }

    function updateWearExactMesh(frame, frameTranslation) {
      wearBindClipDimensions(playbackState.frames);
      if (wearStableFrames !== playbackState.frames) {
        wearStableFrames = playbackState.frames;
        wearStableSidesByFrame = null;
        wearStableBodyAxesByFrame = null;
      }
      const joints = {};
      for (const [name, point] of Object.entries(frame.joints)) {
        joints[name] = toWorldPoint(point, frameTranslation, fixedRoot, true, name);
      }
      if (!wearStableSidesByFrame) {
        wearStableSidesByFrame = wearBuildStableSidesByFrame();
      }
      if (!wearStableBodyAxesByFrame) {
        wearStableBodyAxesByFrame = wearBuildStableBodyAxesByFrame();
      }
      const resolvedFrameIndex = frame.playbackIndex ?? playbackState.frames.indexOf(frame);
      const stableSides = new Map(wearStableSidesByFrame[resolvedFrameIndex] ?? []);
      const nextSides = wearStableSidesByFrame[frame.playbackNextIndex];
      if (nextSides && frame.playbackAlpha > 0) {
        for (const [key, side] of stableSides) {
          const next = nextSides.get(key);
          if (next) stableSides.set(key, side.clone().lerp(next, frame.playbackAlpha).normalize());
        }
      }
      for (const side of ["left", "right"]) {
        for (const [startJoint, endJoint] of [["elbow", "wrist"], ["wrist", "hand"]]) {
          const start = `${side}_${startJoint}`, end = `${side}_${endJoint}`, key = `${start}->${end}`;
          const exported = frame.boneSides?.[key];
          const reference = exported ? new THREE.Vector3(...exported)
            : smplBoneCrossSectionReference(frame, start, end, frameTranslation);
          if (reference) stableSides.set(key, reference);
        }
      }
      wearApplyExportedSoleSides(frame, stableSides);
      wearApplyInferredGraspSides(joints, stableSides, playbackState.sharedObject?.inferredGrasp);
      const stableBodyAxes = wearStableBodyAxesByFrame[resolvedFrameIndex] ?? null;
      const generated = wearBuildHumanoid(joints, stableSides, stableBodyAxes, playbackState.footRestPitchRadians ?? {}, frame.shoeOrientation ?? {});
      if (!generated) {
        wearExactMesh.visible = false;
        return;
      }
      if (typeof updateInferredSharedObject !== "undefined") {
        const group = updateInferredSharedObject.group;
        const capsules = group?.visible ? group.children.slice(3).map(mesh => {
          const height = mesh.geometry.parameters.length;
          const direction = new THREE.Vector3(0, 1, 0).applyQuaternion(mesh.quaternion);
          return {
            start: mesh.position.clone().addScaledVector(direction, -height / 2),
            end: mesh.position.clone().addScaledVector(direction, height / 2),
            radius: mesh.geometry.parameters.radius,
          };
        }) : [];
        // Check the rendered hand's triangle interiors as well as vertices.
        // The analytic capsule encloses its tessellation; overlap is a
        // conservative rejection, not measured finger or rendered-solid contact.
        window.exerciseMotionHandContactEvidence = wearHandSolidEvidence(
          generated, capsules, playbackState.sharedObject);
        const grasp = playbackState.sharedObject?.inferredGrasp;
        if (grasp) {
          const anchors = wearGraspContactPoints(generated, grasp);
          const names = Object.keys(playbackState.sharedObject.localContacts);
          if (names.length !== 2 || names.some(name => !anchors[name]))
            throw new Error("Grasp topology differs from object contacts");
          window.exerciseMotionHandContactEvidence.surfaceAttachment = {
            maximumErrorMeters: Math.max(...names.map((name, i) =>
              anchors[name].distanceTo(group.children[i].position))),
            measuredFingerContacts: false, geometryProvenance: "inferred",
            sourceAdmissionEstablished: false,
            orientationUncertaintyRadians: grasp.orientationUncertaintyRadians,
            contactUncertaintyMeters: grasp.contactUncertaintyMeters,
          };
        }
      }
      const appearance = wearHumanoidGeometry.appearance ?? {};
      const ambientLight = Number(appearance.ambientLightLevel ?? .48);
      const keyLightStrength = Number(appearance.keyLightStrength ?? .32);
      const fillLightStrength = Number(appearance.fillLightStrength ?? .15);
      const hemisphereLightStrength = Number(appearance.hemisphereLightStrength ?? .05);
      const yaw = (
        Number(wearHumanoidGeometry.view?.yawDegrees ?? -28)
        + Number(appearance.keyLightYawOffsetDegrees ?? -25)
      ) * Math.PI / 180;
      const elevation = Number(appearance.keyLightElevationDegrees ?? 50) * Math.PI / 180;
      const keyDirection = new THREE.Vector3(
        Math.sin(yaw) * Math.cos(elevation),
        Math.sin(elevation),
        Math.cos(yaw) * Math.cos(elevation)
      ).normalize();
      const fillDirection = new THREE.Vector3(
        -keyDirection.x,
        Math.abs(keyDirection.y) * .35,
        -keyDirection.z
      ).normalize();
      const positions = [];
      const colors = [];
      for (const face of generated.faces) {
        const points = face.indices.map((index) => generated.vertices[index]);
        if (points.length < 3) continue;
        const normal = wearUnit(
          points[1].clone().sub(points[0]).cross(points[2].clone().sub(points[1])),
          new THREE.Vector3(0, 1, 0)
        );
        const keyDiffuse = Math.max(0, Math.min(1, normal.dot(keyDirection)));
        const fillDiffuse = Math.max(0, Math.min(1, normal.dot(fillDirection)));
        const upperHemisphere = Math.max(0, Math.min(1, normal.y * .5 + .5));
        const level = Math.max(0, Math.min(1,
          ambientLight
          + keyDiffuse * keyLightStrength
          + fillDiffuse * fillLightStrength
          + upperHemisphere * hemisphereLightStrength
        ));
        const color = wearColor(
          face.fill === "joint"
            ? appearance.jointFill ?? "#5a5a5a"
            : appearance.primaryFill ?? "#fe6a07",
          level
        );
        for (let index = 1; index < points.length - 1; index += 1) {
          for (const point of [points[0], points[index], points[index + 1]]) {
            positions.push(point.x, point.y, point.z);
            colors.push(color.r, color.g, color.b);
          }
        }
      }
      wearExactGeometry.setAttribute(
        "position",
        new THREE.Float32BufferAttribute(positions, 3)
      );
      wearExactGeometry.setAttribute(
        "color",
        new THREE.Float32BufferAttribute(colors, 3)
      );
      wearExactGeometry.computeBoundingSphere();
      wearExactMesh.visible = true;
    }
