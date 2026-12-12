import copy
import math
import os
from typing import Any, List

os.environ["PYGAME_HIDE_SUPPORT_PROMPT"] = "hide"

import pygame  # noqa: E402

from drone import Drone  # noqa: E402
from graph import Graph  # noqa: E402
from simulator import Simulator  # noqa: E402
from zone import Zone  # noqa: E402

WIDTH, HEIGHT = 1350, 800
SS = 2  # draw 2x bigger, then shrink = smooth edges
TURN_TIME = 0.6

SIDE = 320  # right panel
TOP = 72
MAP_X, MAP_Y = (WIDTH - SIDE) / 2, (HEIGHT + TOP) / 2

BG = "#1C1D21"
PANEL = "#25272D"
LINE = "#383B45"
NODE_RING = "#555B69"
TEXT = "#E6EDF3"
MUTED = "#8A909C"
DRONE = "#4CC9F0"
START = "#4ADE80"
END = "#FACC15"
PRIORITY = "#A78BFA"
RESTRICTED = "#FB923C"
BLOCKED = "#F87171"

LEGEND = [
    ("Start", START),
    ("End", END),
    ("Priority", PRIORITY),
    ("Restricted", RESTRICTED),
    ("Blocked", BLOCKED),
]

Point = tuple[float, float]


class Render:
    def __init__(
        self,
        zones: List[Zone],
        connections: dict,
        graph: Graph,
        drones: List[Drone],
        simulator: Simulator,
    ):
        # untouched copy of everything, used to start over
        self.snapshot = copy.deepcopy(
            (zones, connections, graph, drones, simulator)
        )

        pygame.init()
        pygame.display.set_caption("Drone Simulation")
        self.screen = pygame.display.set_mode((WIDTH, HEIGHT))
        self.canvas = pygame.Surface((WIDTH * SS, HEIGHT * SS)).convert()
        self.clock = pygame.time.Clock()
        self.fonts: dict = {}

        xs = [z.x for z in zones]
        ys = [z.y for z in zones]
        self.mid = ((min(xs) + max(xs)) / 2, (min(ys) + max(ys)) / 2)
        self.base_scale = min(
            860 / max(max(xs) - min(xs), 1),
            560 / max(max(ys) - min(ys), 1),
            160,
        )
        self.zoom = 1.0
        self.pan = [0.0, 0.0]
        self.speed = 1.0
        self.time = 0.0
        self.load(zones, connections, graph, drones, simulator)

    def load(self, zones: List[Zone], connections: dict, graph: Graph,
             drones: List[Drone], simulator: Simulator) -> None:
        self.zones = zones
        self.connections = connections
        self.graph = graph
        self.drones = drones
        self.simulator = simulator
        self.zone_lookup = {z.name: z for z in zones}
        self.turns = 0
        self.started = False
        self.paused = False
        self.old = [self.world_pos(d) for d in drones]
        self.new = list(self.old)
        self.progress = 1.0
        self.selected: int | None = None
        self.history = [[p] for p in self.old]

    def restart(self) -> None:
        self.load(*copy.deepcopy(self.snapshot))
        self.started = True

    # ---------- positions ----------

    def world_pos(self, drone: Drone) -> Point:
        place: Any = drone.current_zone()
        if hasattr(place, "from_dst"):  # between two zones
            a, b = place.from_dst, place.to_dst
            return (a.x + b.x) / 2, (a.y + b.y) / 2
        return place.x, place.y

    def to_screen(self, point: Point) -> Point:
        scale = self.base_scale * self.zoom
        return (
            MAP_X + (point[0] - self.mid[0]) * scale + self.pan[0],
            MAP_Y + (point[1] - self.mid[1]) * scale + self.pan[1],
        )

    def node_radius(self) -> float:
        return max(9, min(self.base_scale * self.zoom * 0.2, 24))

    def drone_positions(self) -> List[Point]:
        t = self.progress * self.progress * (3 - 2 * self.progress)
        return [
            (a[0] + (b[0] - a[0]) * t, a[1] + (b[1] - a[1]) * t)
            for a, b in zip(self.old, self.new)
        ]

    # ---------- drawing ----------

    def circle(self, color: Any, pos: Point, radius: float,
               width: int = 0) -> None:
        pygame.draw.circle(
            self.canvas, color, (pos[0] * SS, pos[1] * SS),
            radius * SS, width * SS,
        )

    def line(self, color: Any, a: Point, b: Point,
             width: int = 2) -> None:
        pygame.draw.line(
            self.canvas, color, (a[0] * SS, a[1] * SS),
            (b[0] * SS, b[1] * SS), width * SS,
        )

    def text(self, value: str, pos: Point, size: int = 14,
             color: Any = TEXT,
             anchor: str = "topleft",
             bold: bool = False) -> None:
        key = (size, bold)
        if key not in self.fonts:
            self.fonts[key] = pygame.font.SysFont(
                "inter,segoeui,ubuntu,dejavusans", size * SS, bold=bold
            )
        image = self.fonts[key].render(value, True, color)
        rect = image.get_rect(**{anchor: (pos[0] * SS, pos[1] * SS)})
        self.canvas.blit(image, rect)

    def box(self, color: Any, x: float, y: float, w: float, h: float,
            radius: int = 10, width: int = 0) -> None:
        pygame.draw.rect(
            self.canvas, color, (x * SS, y * SS, w * SS, h * SS),
            width * SS, border_radius=radius * SS,
        )

    def glow(self, color: str, pos: Point, radius: float) -> None:
        size = int(radius * SS)
        layer = pygame.Surface((size * 2, size * 2), pygame.SRCALPHA)
        rgb = pygame.Color(color)[:3]
        for i in range(8):
            pygame.draw.circle(
                layer, (*rgb, 9), (size, size), size * (8 - i) // 8
            )
        self.canvas.blit(layer, (pos[0] * SS - size, pos[1] * SS - size))

    def draw_grid(self) -> None:
        for x in range(20, WIDTH - SIDE, 36):
            for y in range(TOP + 20, HEIGHT, 36):
                self.circle(LINE, (x, y), 1)

    def draw_connections(self) -> None:
        busy = set()
        if self.progress < 1:
            for a, b in zip(self.old, self.new):
                if a != b:
                    busy.add((self.to_screen(a), self.to_screen(b)))

        for name, neighbors in self.connections.items():
            zone = self.zone_lookup[name]
            start = self.to_screen((zone.x, zone.y))
            for other, _ in neighbors:
                end = self.to_screen((other.x, other.y))
                self.line(PANEL, start, end, 10)
                self.line(LINE, start, end, 2)

        for start, end in busy:  # moving dots on active routes
            self.line("#245A70", start, end, 4)
            for i in range(5):
                t = (i / 5 + self.time) % 1
                dot = (start[0] + (end[0] - start[0]) * t,
                       start[1] + (end[1] - start[1]) * t)
                self.circle(DRONE, dot, 2)

    def zone_color(self, zone: Zone) -> str:
        if zone.name == self.graph.start_hub.name:
            return START
        if zone.name == self.graph.end_hub.name:
            return END
        if zone.is_zone_blocked():
            return BLOCKED
        if zone.is_zone_restricted():
            return RESTRICTED
        if zone.is_zone_priority():
            return PRIORITY
        return NODE_RING

    def draw_zones(self) -> None:
        radius = self.node_radius()
        hubs = (self.graph.start_hub.name, self.graph.end_hub.name)
        for zone in self.zones:
            pos = self.to_screen((zone.x, zone.y))
            color = self.zone_color(zone)
            if zone.name in hubs:
                pulse = 1 + 0.15 * math.sin(self.time * 3)
                self.glow(color, pos, radius * 3 * pulse)
            self.circle(BG, pos, radius + 6)
            self.circle(color, pos, radius + 6, 1)
            self.circle(PANEL, pos, radius)
            self.circle(color, pos, radius, 2)
            if self.base_scale * self.zoom >= 95:
                below = (pos[0], pos[1] + radius + 10)
                self.text(zone.name, below, 12, MUTED, "midtop")

    def draw_quad(self, pos: Point, size: float, color: str) -> None:
        x, y = pos
        for i, (dx, dy) in enumerate(((-1, -1), (1, -1), (1, 1), (-1, 1))):
            rotor = (x + dx * size, y + dy * size)
            self.line(color, pos, rotor, 2)
            self.circle(color, rotor, size * 0.55, 1)
            angle = self.time * 18 + i
            bx = math.cos(angle) * size * 0.5
            by = math.sin(angle) * size * 0.5
            self.line(TEXT, (rotor[0] - bx, rotor[1] - by),
                      (rotor[0] + bx, rotor[1] + by), 1)
        self.circle(color, pos, size * 0.55)

    def draw_drones(self) -> None:
        size = max(6, self.node_radius() * 0.5)
        if self.selected is not None:  # path of the selected drone
            path = self.history[self.selected]
            for a, b in zip(path, path[1:]):
                self.line(END, self.to_screen(a), self.to_screen(b), 3)

        groups: dict = {}
        for i, point in enumerate(self.drone_positions()):
            x, y = self.to_screen(point)
            groups.setdefault((round(x), round(y)), []).append(i)

        for pos, group in groups.items():
            picked = self.selected in group
            color = END if picked else DRONE
            hover = math.sin(self.time * 4 + group[0]) * 2
            body = (pos[0], pos[1] + hover)
            self.glow(color, body, size * 3.5)
            self.draw_quad(body, size, color)
            if len(group) > 1 or picked:
                first = self.selected if picked else group[0]
                label = self.drones[first].id
                if len(group) > 1:
                    label = f"x{len(group)}"
                tag = (pos[0] + size + 4, pos[1] - size - 22)
                self.box(color, tag[0], tag[1], 34, 18, 5)
                self.text(label, (tag[0] + 17, tag[1] + 9), 12, BG,
                          "center", True)

    def drone_state(self, i: int) -> str:
        place = self.drones[i].current_zone()
        name = getattr(place, "name", None)
        if name == self.graph.end_hub.name:
            return END
        if name == self.graph.start_hub.name:
            return NODE_RING
        return DRONE

    def fleet_cells(self) -> list:
        cols = 8 if len(self.drones) <= 40 else 14
        step = 288 / cols
        rows = math.ceil(len(self.drones) / cols)
        height = min(step, 480 / max(rows, 1))
        return [
            pygame.Rect(
                WIDTH - SIDE + 16 + (i % cols) * step,
                250 + (i // cols) * height,
                step - 4, height - 4,
            )
            for i in range(len(self.drones))
        ]

    def draw_panel(self) -> None:
        left = WIDTH - SIDE + 16
        self.box(PANEL, WIDTH - SIDE, TOP, SIDE, HEIGHT - TOP, 0)

        total = len(self.drones)
        done = sum(self.drone_state(i) == END for i in range(total))
        self.text("Turn", (left, 90), 13, MUTED)
        self.text(str(self.turns), (left, 108), 40, bold=True)
        self.text("Delivered", (left + 140, 90), 13, MUTED)
        self.text(f"{done}/{total}", (left + 140, 108), 40, END, bold=True)
        self.box(LINE, left, 174, 288, 8, 4)
        if done:
            self.box(END, left, 174, 288 * done / max(total, 1), 8, 4)

        self.text("Fleet", (left, 220), 15, bold=True)
        for i, cell in enumerate(self.fleet_cells()):
            self.box(self.drone_state(i), *cell, 4)
            if self.selected == i:
                self.box(TEXT, *cell, 4, 2)
            if len(self.drones) <= 40:
                self.text(self.drones[i].id, cell.center, 11, BG,
                          "center", True)

    def draw_header(self) -> None:
        if not self.started:
            status, color = "Ready: press Enter", END
        elif self.paused:
            status, color = "Paused", RESTRICTED
        elif self.simulator.is_running or self.progress < 1:
            status, color = "Live", START
        else:
            status, color = "Mission complete", DRONE
        self.box(PANEL, 0, 0, WIDTH, TOP, 0)
        self.text("Drone Control", (24, 36), 24, anchor="midleft",
                  bold=True)
        self.circle(color, (230, 36), 5)
        self.text(status, (244, 36), 15, anchor="midleft")
        keys = (f"Speed {self.speed:g}x (+/-)    Space pause    "
                "R start over    Arrows move    "
                "C center")
        self.text(keys, (WIDTH - 24, 36), 13, MUTED, "midright")

    def draw_legend(self) -> None:
        for i, (label, color) in enumerate(LEGEND):
            x, y = 32 + i * 110, HEIGHT - 28
            self.circle(color, (x, y), 5, 2)
            self.text(label, (x + 12, y), 13, MUTED, "midleft")

    def draw_tooltip(self) -> None:
        mx, my = pygame.mouse.get_pos()
        if mx > WIDTH - SIDE or my < TOP:
            return
        for zone in self.zones:
            x, y = self.to_screen((zone.x, zone.y))
            if math.hypot(mx - x, my - y) > self.node_radius() + 6:
                continue
            here = sum(d.current_zone() is zone for d in self.drones)
            self.box(PANEL, mx + 14, my + 14, 170, 52)
            self.box(self.zone_color(zone), mx + 14, my + 14, 170, 52,
                     10, 1)
            self.text(zone.name, (mx + 26, my + 22), 14, bold=True)
            self.text(f"{here} drones here", (mx + 26, my + 43), 12, MUTED)
            return

    def draw(self) -> None:
        self.canvas.fill(BG)
        self.draw_grid()
        self.draw_connections()
        self.draw_zones()
        self.draw_drones()
        self.draw_panel()
        self.draw_header()
        self.draw_legend()
        self.draw_tooltip()
        pygame.transform.smoothscale(
            self.canvas, (WIDTH, HEIGHT), self.screen
        )
        pygame.display.flip()

    # ---------- loop ----------

    def handle_event(self, event: pygame.event.Event) -> bool:
        if event.type == pygame.QUIT:
            return False
        if event.type == pygame.MOUSEWHEEL:
            zoom = self.zoom * 1.1 ** event.y
            self.zoom = max(0.3, min(zoom, 4.0))
        elif (event.type == pygame.MOUSEBUTTONDOWN
              and event.button == 1):
            for i, cell in enumerate(self.fleet_cells()):
                if cell.collidepoint(event.pos):
                    self.selected = None if self.selected == i else i
        elif event.type == pygame.MOUSEMOTION and event.buttons[0]:
            self.pan[0] += event.rel[0]
            self.pan[1] += event.rel[1]
        elif event.type == pygame.KEYDOWN:
            if event.key == pygame.K_ESCAPE:
                return False
            if event.key == pygame.K_RETURN:
                self.started = True
            elif event.key == pygame.K_SPACE and self.started:
                self.paused = not self.paused
            elif event.key == pygame.K_r:
                self.restart()
            elif event.key == pygame.K_c:  # center the view
                self.zoom, self.pan = 1.0, [0.0, 0.0]
            elif event.unicode == "+":
                self.speed = min(self.speed * 2, 4.0)
            elif event.unicode == "-":
                self.speed = max(self.speed / 2, 0.25)
        return True

    def update(self, dt: float) -> None:
        self.time += dt
        if not self.started or self.paused:
            return
        if self.progress < 1:
            step = dt * self.speed / TURN_TIME
            self.progress = min(1.0, self.progress + step)
        elif self.simulator.is_running:
            self.old = self.new
            self.turns = self.simulator.play()
            self.new = [self.world_pos(d) for d in self.drones]
            self.progress = 0.0
            for path, a, b in zip(self.history, self.old, self.new):
                if a != b:
                    path.append(b)

    def play(self) -> None:
        running = True
        while running:
            dt = self.clock.tick(60) / 1000
            for event in pygame.event.get():
                running = self.handle_event(event) and running
            held = pygame.key.get_pressed()  # hold arrows to move
            direction = held[pygame.K_RIGHT] - held[pygame.K_LEFT]
            self.pan[0] += direction * 500 * dt
            self.update(dt)
            self.draw()

        print(f"\n\033[92m>> Simulation completed in {self.turns} "
              "turns\033[0m")
        pygame.quit()