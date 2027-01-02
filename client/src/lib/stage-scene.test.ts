import {
  type BufferGeometry,
  type Color,
  DirectionalLight,
  HemisphereLight,
  LinearSRGBColorSpace,
  LineSegments,
  type Material,
  Mesh,
  MeshBasicMaterial,
  MeshLambertMaterial,
  type Object3D,
  PerspectiveCamera,
  Raycaster,
  type Scene,
  Texture,
  TextureLoader,
  Vector2,
  Vector3,
} from "three";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { PLACED, STAGE, type StageView } from "@/test/stage";

import type { SetPart, WallPicture } from "./api";
import { aim, openStage, stageScene, type StageRenderer } from "./stage-scene";

const { parts, views } = STAGE;

/** The shared scene with everyone in a shot, its pictures there at once. */
function shown(shot: string) {
  const stage = stageScene(parts, (_, loaded) => {
    loaded();
    return new Texture();
  });
  stage.show(parts.shots[shot], PLACED);
  stage.scene.updateMatrixWorld(true);
  return stage;
}

function cameraOf(view: StageView): PerspectiveCamera {
  const camera = new PerspectiveCamera();
  camera.aspect = view.width / view.height;
  aim(camera, view.camera);
  camera.updateMatrixWorld();
  return camera;
}

function meshes(scene: Object3D): Mesh[] {
  const found: Mesh[] = [];
  scene.traverse((each) => {
    if (each instanceof Mesh) found.push(each);
  });
  return found;
}

/** A colour as #rrggbb, of its own numbers. */
function written(colour: Color): string {
  return `#${colour.getHexString(LinearSRGBColorSpace)}`;
}

/** The light on a surface facing this way, as a share of its colour: the sum three's shader makes of the scene's. */
function lightOn(scene: Scene, normal: Vector3): number {
  let light = 0;
  scene.traverse((each) => {
    if (each instanceof HemisphereLight) {
      const up = 0.5 * normal.dot(each.position.clone().normalize()) + 0.5;
      light += (each.groundColor.r + (each.color.r - each.groundColor.r) * up) * each.intensity;
    } else if (each instanceof DirectionalLight) {
      light += Math.max(normal.dot(each.position.clone().normalize()), 0) * each.color.r * each.intensity;
    }
  });
  return light / Math.PI;
}

/** What a view's ray meets first in the scene. */
function met(view: StageView, camera: PerspectiveCamera, scene: Scene, [x, y]: [number, number]) {
  const raycaster = new Raycaster();
  const across = ((x + 0.5) / view.width) * 2 - 1;
  raycaster.setFromCamera(new Vector2(across, 1 - ((y + 0.5) / view.height) * 2), camera);
  const [hit] = raycaster.intersectObjects(meshes(scene), false);
  const mesh = hit.object as Mesh;
  const normal = hit.normal!.clone().applyNormalMatrix(mesh.normalMatrix.getNormalMatrix(mesh.matrixWorld));
  const material = Array.isArray(mesh.material) ? mesh.material[hit.face!.materialIndex] : mesh.material;
  // The limbs of a figure have no name of their own.
  return { sees: mesh.name || mesh.parent!.name, distance: hit.distance, normal, material, uv: hit.uv! };
}

describe.each(views)("the shared scene, seen $name", (view) => {
  const { scene } = shown(view.shot);
  const camera = cameraOf(view);

  it("has every place where the server's picture has it", () => {
    expect(view.points.length).toBeGreaterThan(0);
    for (const { at, falls } of view.points) {
      const place = new Vector3(...at).project(camera);
      const [x, y] = [((place.x + 1) / 2) * view.width, ((1 - place.y) / 2) * view.height];
      expect(Math.hypot(x - falls[0], y - falls[1]), `${at}`).toBeLessThan(0.01);
    }
  });

  it("shows the same thing at every pixel, in the same place and the same colour", () => {
    expect(view.rays.length).toBeGreaterThan(100);
    for (const ray of view.rays) {
      const at = `${view.name}, pixel ${ray.pixel}`;
      const { sees, distance, normal, material, uv } = met(view, camera, scene, ray.pixel);
      expect(sees, at).toBe(ray.sees);
      expect(Math.abs(distance - ray.distance), at).toBeLessThan(0.005);
      const turned = (Math.acos(Math.min(normal.dot(new Vector3(...ray.normal)), 1)) * 180) / Math.PI;
      expect(turned, at).toBeLessThan(1.5);

      let colour: number[];
      if (material instanceof MeshLambertMaterial) {
        colour = material.color.toArray().map((each) => Math.min(each * lightOn(scene, normal), 1));
      } else {
        colour = (material as MeshBasicMaterial).color.toArray();
      }
      if (ray.spot) {
        // Where on the image it is, from its top left. The image is a gradient: its colour there is the spot, and blue.
        const spot = [uv.x, 1 - uv.y];
        spot.forEach((each, side) => expect(Math.abs(each - ray.spot![side]), at).toBeLessThan(0.005));
        colour = [colour[0] * spot[0], colour[1] * spot[1], colour[2]];
      }
      colour.forEach((each, channel) => {
        expect(Math.abs(each * 255 - ray.drawn[channel]), at).toBeLessThan(0.01 * 255);
      });
    }
  });
});

describe("stageScene", () => {
  it("lines the set's edges and its pictures', in the colours it's given, and nobody", () => {
    const { scene } = shown("shot_01");
    const lines = new Map<string, [number, string]>();
    scene.traverse((each) => {
      if (each instanceof LineSegments) {
        lines.set(each.parent!.name, [each.geometry.getAttribute("position").count / 2, written(each.material.color)]);
      }
    });
    // A box has 12 edges, a picture 4, and a cylinder those of its two ends, 48 sides each: none along its side.
    const { colour, room_colour } = parts.look.edges;
    expect(Object.fromEntries(lines)).toEqual({
      room: [12, room_colour], cabinet: [12, colour], bench: [12, colour], Radio: [12, colour], post: [96, colour],
      lamp: [96, colour], poster: [4, colour], neon: [4, colour], clock: [4, colour], "way out": [4, colour],
    });
    expect(written(scene.background as Color)).toBe(parts.look.background);
  });

  it("shows only the last people it's told to", () => {
    const stage = shown("shot_01");
    const there = () => new Set(meshes(stage.scene).map((mesh) => mesh.name || mesh.parent!.name));
    expect(there()).toContain("Mara");
    stage.show(parts.shots.shot_02.filter((person) => person.character === null));
    expect(there()).toContain("visitor");
    expect(there()).not.toContain("Mara");
  });

  it("shows the placed props it's told to, and none of those in the parts", () => {
    const stage = shown("shot_01");
    stage.show(parts.shots.shot_01);
    expect(stage.scene.getObjectByName("Radio")).toBeUndefined();
    expect(stage.scene.getObjectByName("cabinet")).toBeDefined();
    const cup = { ...PLACED[0], name: "Cup", colour: "#ffe11a", size: [0.1, 0.1, 0.2] as [number, number, number] };
    stage.show([], [PLACED[0], cup]);
    stage.show([], [cup]);
    expect(stage.scene.getObjectByName("Radio")).toBeUndefined();
    const mesh = stage.scene.getObjectByName("Cup") as Mesh<BufferGeometry, MeshLambertMaterial>;
    expect(written(mesh.material.color)).toBe("#ffe11a");
  });

  it("makes nothing anew for a prop that's resized or given another colour", () => {
    const stage = shown("shot_01");
    const made = () =>
      meshes(stage.scene).filter(({ name }) => name === "Radio").flatMap((mesh) => [
        ...[mesh.geometry, mesh.material, (mesh.children[0] as LineSegments).geometry],
      ]);
    const before = made();
    expect(before).toHaveLength(3);
    for (const size of [[1, 2, 0.5], [0.2, 0.2, 1]] satisfies [number, number, number][]) {
      stage.show([], [{ ...PLACED[0], size, colour: "#123456" }]);
      made().forEach((one, place) => expect(one).toBe(before[place]));
    }
  });

  it("makes a body's shapes as someone is first shown in it, and only then", () => {
    const stage = shown("shot_01");
    const [mara] = parts.shots.shot_01;
    const shapes = () => new Set(meshes(stage.scene).filter((mesh) => mesh.parent!.name === "Mara").map((mesh) => mesh.geometry));
    const standing = shapes();
    const gone: BufferGeometry[] = [];
    // Nobody sits on the cabinet, whose body the parts have too.
    const cabinet = parts.bodies.findIndex((body) => body.seat_height === 1);
    stage.show([{ ...mara, body: cabinet }]);
    const sitting = shapes();
    expect(sitting.size).toBe(parts.bodies[cabinet].parts.length);
    expect([...sitting].some((shape) => standing.has(shape))).toBe(false);
    stage.show([mara]);
    expect(shapes()).toEqual(standing);
    stage.show([{ ...mara, body: cabinet, position: [1, 1] }]);
    expect(shapes()).toEqual(sitting);

    for (const shape of [...standing, ...sitting]) shape.addEventListener("dispose", () => gone.push(shape));
    stage.dispose();
    expect(new Set(gone)).toEqual(new Set([...standing, ...sitting]));
  });

  it("asks for each image once, and hides the pictures cut out of one until it's there", () => {
    const asked: [WallPicture, () => void][] = [];
    const { scene } = stageScene(parts, (part, loaded) => {
      asked.push([part, loaded]);
      return new Texture();
    });
    const visible = () => ["poster", "neon", "clock", "way out"].filter((name) => scene.getObjectByName(name)!.visible);

    expect(asked.map(([part]) => [part.image, part.take])).toEqual([[null, 2], ["from_the_stairs", 1]]);
    expect(visible()).toEqual([]);
    asked[0][1]();
    expect(visible()).toEqual(["poster", "clock", "way out"]);
    asked[1][1]();
    expect(visible()).toEqual(["poster", "neon", "clock", "way out"]);
  });

  it("leaves out the pictures seen from behind, before and after their images are there", () => {
    const arrive: (() => void)[] = [];
    const { scene, seenFrom } = stageScene(parts, (_, loaded) => {
      arrive.push(loaded);
      return new Texture();
    });
    const visible = () => ["poster", "neon", "clock", "way out"].filter((name) => scene.getObjectByName(name)!.visible);

    // From past the right wall and the entrance, whose backs are towards it.
    seenFrom(new Vector3(9, -6, 8));
    expect(visible()).toEqual([]);
    for (const loaded of arrive) loaded();
    expect(visible()).toEqual(["poster", "clock"]);
    seenFrom(new Vector3(-5, 12, 8));
    expect(visible()).toEqual(["neon", "way out"]);
    // In the room there's nothing to look through.
    seenFrom(new Vector3(2, 3, 1.6));
    expect(visible()).toEqual(["poster", "neon", "clock", "way out"]);
  });

  it("shows the first of two pictures that lie over each other, as the server does, whichever is larger", () => {
    const clock = parts.parts.find((part): part is WallPicture => part.name === "clock")!;
    const [mural, poster, beside] = [
      { ...clock, name: "mural", size: [3, 2] as [number, number] },
      { ...clock, name: "poster", size: [1, 1] as [number, number] },
      { ...clock, name: "beside", center: [clock.center[0], clock.center[1] + 3, clock.center[2]] as [number, number, number] },
    ];
    const nearest = (hung: WallPicture[]) => {
      const { scene } = stageScene({ ...parts, parts: hung }, (_, loaded) => {
        loaded();
        return new Texture();
      });
      scene.updateMatrixWorld(true);
      const [x, y, z] = clock.center;
      const hits = new Raycaster(new Vector3(x + 2, y + 0.2, z + 0.1), new Vector3(-1, 0, 0)).intersectObjects(meshes(scene), false);
      const [first, second] = hits.filter(({ object }) => object.name !== "room");
      // Apart enough for the graphics card to tell.
      expect(second.distance - first.distance).toBeGreaterThan(0.001);
      return [first.object.name, second.object.name];
    };
    expect(nearest([mural, poster])).toEqual(["mural", "poster"]);
    expect(nearest([poster, mural])).toEqual(["poster", "mural"]);

    // One that's under no other hangs where the server has it, and none is hung in its wall.
    const many = [mural, beside, ...Array.from({ length: 12 }, (_, index) => ({ ...poster, name: `poster ${index}` }))];
    const { scene } = stageScene({ ...parts, parts: many }, () => new Texture());
    expect(scene.getObjectByName("beside")!.position.toArray()).toEqual(beside.center);
    for (const { name } of many) expect(scene.getObjectByName(name)!.position.x).toBeGreaterThan(0.001);
  });

  it("lets go of every shape, material and image", () => {
    const stage = shown("shot_01");
    const held = new Set<{ addEventListener: (type: "dispose", listener: () => void) => void }>();
    const hold = () =>
      stage.scene.traverse((each) => {
        const { geometry, material } = each as Partial<Mesh>;
        if (geometry) held.add(geometry);
        for (const one of [material ?? []].flat()) {
          held.add(one as Material);
          if (one instanceof MeshBasicMaterial && one.map) held.add(one.map);
        }
      });
    hold();
    // Someone who's no longer shown is let go of too.
    stage.show(parts.shots.shot_02.slice(1));
    hold();
    const gone = new Set<unknown>();
    for (const one of held) one.addEventListener("dispose", () => gone.add(one));

    stage.dispose();

    expect(held.size).toBeGreaterThan(40);
    expect(gone).toEqual(held);
  });
});

describe("openStage", () => {
  let frames: Map<number, () => void>;
  let loaded: (() => void)[];
  const nextFrame = () => {
    const due = [...frames.values()];
    frames.clear();
    for (const draw of due) draw();
  };
  const canvasOf = (getContext: () => unknown = () => null) =>
    Object.assign(new EventTarget(), { getContext }) as unknown as HTMLCanvasElement;
  const rendererOf = () => ({
    setPixelRatio: vi.fn(),
    setSize: vi.fn(),
    render: vi.fn<StageRenderer["render"]>(),
    forceContextLoss: vi.fn(),
    dispose: vi.fn(),
  });

  beforeEach(() => {
    frames = new Map();
    loaded = [];
    let asked = 0;
    vi.stubGlobal("requestAnimationFrame", (draw: () => void) => {
      frames.set(++asked, draw);
      return asked;
    });
    vi.stubGlobal("cancelAnimationFrame", (frame: number) => frames.delete(frame));
    vi.stubGlobal("window", { devicePixelRatio: 3 });
    vi.spyOn(TextureLoader.prototype, "load").mockImplementation((_, whenLoaded) => {
      const texture = new Texture<HTMLImageElement>();
      loaded.push(() => whenLoaded?.(texture));
      return texture;
    });
  });
  afterEach(() => {
    vi.unstubAllGlobals();
    vi.restoreAllMocks();
  });

  it("draws once for all that changes before the next frame, and at once in a new size", () => {
    const renderer = rendererOf();
    const stage = openStage(canvasOf(), parts, (part) => `/${part.image}/${part.take}`, vi.fn(), () => renderer)!;
    expect(vi.mocked(TextureLoader.prototype.load).mock.calls.map(([url]) => url)).toEqual([
      "/null/2", "/from_the_stairs/1",
    ]);

    stage.show(parts.shots.shot_01);
    stage.aim(views[0].camera);
    loaded[0]();
    expect(renderer.render).not.toHaveBeenCalled();
    nextFrame();
    expect(renderer.render).toHaveBeenCalledTimes(1);

    stage.aim(views[1].camera);
    stage.resize(320, 180);
    expect(renderer.render).toHaveBeenCalledTimes(2);
    expect(renderer.setPixelRatio).toHaveBeenLastCalledWith(2);
    expect(renderer.setSize).toHaveBeenLastCalledWith(320, 180, false);
    expect((renderer.render.mock.lastCall![1] as PerspectiveCamera).aspect).toBe(320 / 180);
    // The new size's drawing had the new camera in it already.
    nextFrame();
    expect(renderer.render).toHaveBeenCalledTimes(2);
  });

  it("sees to the room's far corner from wherever the camera is, one left outside by a smaller set too", () => {
    const renderer = rendererOf();
    const stage = openStage(canvasOf(), parts, () => "", vi.fn(), () => renderer)!;
    const [width, depth] = parts.room.size;
    for (const position of [[width / 2, 1, 1.5], [0, depth + 9, 1.5]] as [number, number, number][]) {
      stage.aim({ position, look_at: [width / 2, 0, 1], vertical_fov: 40 });
      nextFrame();
      const seen = renderer.render.mock.lastCall![1] as PerspectiveCamera;
      const corners = [0, width].flatMap((x) => [0, depth].map((y) => new Vector3(x, y, 0).distanceTo(new Vector3(...position))));
      expect(seen.far).toBeGreaterThan(Math.max(...corners));
    }
  });

  it("says when the browser takes the drawing away, and draws again once it's back", () => {
    const renderer = rendererOf();
    const canvas = canvasOf();
    const lost = vi.fn();
    openStage(canvas, parts, () => "", lost, () => renderer);

    canvas.dispatchEvent(new Event("webglcontextlost"));
    expect(lost.mock.calls).toEqual([[true]]);
    canvas.dispatchEvent(new Event("webglcontextrestored"));
    expect(lost.mock.calls).toEqual([[true], [false]]);
    nextFrame();
    expect(renderer.render).toHaveBeenCalledTimes(1);
  });

  it.each([true, false])("draws nothing once it's let go of (with a frame asked for: %s)", (asked) => {
    const renderer = rendererOf();
    const canvas = canvasOf();
    const lost = vi.fn();
    const stage = openStage(canvas, parts, () => "", lost, () => renderer)!;
    if (asked) stage.aim(views[0].camera);

    stage.dispose();
    // An image that arrives late, and the drawing that's taken away because it was let go of.
    loaded[0]();
    nextFrame();
    canvas.dispatchEvent(new Event("webglcontextlost"));

    expect(renderer.render).not.toHaveBeenCalled();
    expect(lost).not.toHaveBeenCalled();
    expect([renderer.forceContextLoss, renderer.dispose].map((each) => each.mock.calls.length)).toEqual([1, 1]);
  });

  it("is null for a browser without WebGL", () => {
    const refuses = () => {
      throw new Error("No WebGL");
    };
    expect(openStage(canvasOf(), parts, () => "", vi.fn())).toBeNull();
    expect(openStage(canvasOf(refuses), parts, () => "", vi.fn())).toBeNull();
  });
});

describe("furnishing a set again", () => {
  /** What a view's ray meets, without the objects it's of. */
  const seenBy = (view: StageView, scene: Scene, pixel: [number, number]) => {
    const { sees, distance, normal, material, uv } = met(view, cameraOf(view), scene, pixel);
    const { color } = material as MeshLambertMaterial;
    const picture = material instanceof MeshBasicMaterial && material.map !== null;
    return { sees, distance, normal: normal.toArray(), colour: written(color), glows: material instanceof MeshBasicMaterial,
             ...(picture && { uv: uv.toArray() }) };
  };
  /** The shared set in a room a metre wider, lower and repainted, with everything in it moved, turned, sized or lit. */
  const room = { ...parts.room, size: [5, 6, 2.8] as [number, number, number], walls: "#204060", floor: "#111111" };
  const changed = parts.parts.map((part, index): SetPart => {
    const center: [number, number, number] = [part.center[0] + 0.2, part.center[1] - 0.1 * index, part.center[2] - 0.1];
    if (part.kind === "picture") return { ...part, center, size: [part.size[0] * 1.3, part.size[1]], brightness: 1 };
    if (part.kind === "cylinder") return { ...part, center, radius: 0.3, height: part.height * 0.8, glow: !part.glow };
    return { ...part, center, size: [0.8, 0.9, part.size[2] * 1.5], turn: part.turn + 20, colour: "#123456" };
  });
  const opened = (now: { room: typeof room; parts: SetPart[] }) => {
    const stage = stageScene({ ...parts, ...now }, (_, loaded) => {
      loaded();
      return new Texture();
    });
    stage.scene.updateMatrixWorld(true);
    return stage;
  };

  it("draws what opening with it draws, ray by ray", () => {
    const stage = opened(parts);
    // The cabinet's first, and a cylinder where a box was: what stands at a place in the list can be another kind of thing.
    const ways = [changed, changed.toSpliced(0, 1), parts.parts];
    for (const now of ways) {
      const of = now === parts.parts ? parts.room : room;
      stage.furnish(of, now);
      stage.scene.updateMatrixWorld(true);
      const anew = opened({ room: of, parts: now });
      const found = new Set<string>();
      for (const view of views) {
        for (const { pixel } of view.rays) {
          const ray = seenBy(view, stage.scene, pixel);
          expect(ray, `${view.name}, pixel ${pixel}`).toEqual(seenBy(view, anew.scene, pixel));
          found.add(ray.sees);
        }
      }
      expect(found.size).toBeGreaterThan(6);
    }
  });

  it("only moves what's there: nothing is made anew, and an image isn't asked for again", () => {
    const load = vi.fn((_: WallPicture, loaded: () => void) => {
      loaded();
      return new Texture();
    });
    const stage = stageScene(parts, load);
    const held = () =>
      meshes(stage.scene).flatMap((mesh) => [mesh, mesh.geometry, mesh.material, (mesh.children[0] as LineSegments).geometry]);
    const before = held();
    stage.furnish(room, parts.parts.map((part) => ({ ...part, center: [1, 1, 1] })));
    expect(held().every((each, index) => each === before[index])).toBe(true);
    expect(load).toHaveBeenCalledTimes(2);

    // A sign that's taken out, and put back by Undo.
    stage.furnish(room, parts.parts.filter((part) => part.name !== "poster"));
    expect(stage.scene.getObjectByName("poster")).toBeUndefined();
    stage.furnish(room, parts.parts);
    expect(held().every((each) => before.includes(each))).toBe(true);
    expect(load).toHaveBeenCalledTimes(2);
  });

  it("cuts a sign anew out of another place of its image, or of another take of that", () => {
    const load = vi.fn((_: WallPicture, loaded: () => void) => {
      loaded();
      return new Texture();
    });
    const stage = stageScene(parts, load);
    const poster = () => stage.scene.getObjectByName("poster") as Mesh<BufferGeometry, MeshBasicMaterial>;
    const [first, { map }] = [poster(), poster().material];
    const other = (changes: Partial<WallPicture>) =>
      stage.furnish(parts.room, parts.parts.map((part) => (part.kind === "picture" && part.name === "poster" ? { ...part, ...changes } : part)));
    other({ crop: [0, 0, 0.5, 0.5] });
    expect(poster()).not.toBe(first);
    expect(poster().geometry.getAttribute("uv").getX(0)).toBe(0);
    expect(poster().material.map).toBe(map);
    other({ take: 9 });
    expect(load).toHaveBeenCalledTimes(3);
    expect(poster().material.map).not.toBe(map);
  });

  it("leaves out a picture that's been moved by where it is now", () => {
    const stage = opened(parts);
    stage.seenFrom(new Vector3(4.5, 3, 1.5));
    expect(stage.scene.getObjectByName("neon")!.visible).toBe(false);
    stage.furnish(room, parts.parts.map((part) => (part.name === "neon" ? { ...part, center: [4.988, 4.4, 2] } : part)));
    expect(stage.scene.getObjectByName("neon")!.visible).toBe(true);
  });

  it("lets go of what it came to hold", () => {
    const stage = opened({ room, parts: [] });
    stage.furnish(room, changed);
    const held = new Set(
      meshes(stage.scene).flatMap((mesh) => [mesh.geometry, ...[mesh.material].flat(), (mesh.children[0] as LineSegments).geometry]),
    );
    expect(held.size).toBeGreaterThan(15);
    const gone = new Set<unknown>();
    for (const one of held) one.addEventListener("dispose", () => gone.add(one));
    stage.dispose();
    expect(gone).toEqual(held);
  });
});
