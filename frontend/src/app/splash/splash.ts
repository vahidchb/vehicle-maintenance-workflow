import { Component, EventEmitter, OnDestroy, OnInit, Output, signal } from '@angular/core';

const INTRO_DURATION_MS = 7600;
const FADE_DURATION_MS = 500;

@Component({
  selector: 'app-splash',
  standalone: true,
  templateUrl: './splash.html',
  styleUrl: './splash.css',
})
export class SplashComponent implements OnInit, OnDestroy {
  @Output() done = new EventEmitter<void>();

  leaving = signal(false);
  private finishTimer: ReturnType<typeof setTimeout> | null = null;
  private removeTimer: ReturnType<typeof setTimeout> | null = null;

  ngOnInit(): void {
    const reducedMotion = window.matchMedia('(prefers-reduced-motion: reduce)').matches;
    this.finishTimer = setTimeout(
      () => this.startLeaving(),
      reducedMotion ? 1300 : INTRO_DURATION_MS,
    );
  }

  ngOnDestroy(): void {
    this.clearTimers();
  }

  skip(): void {
    this.startLeaving();
  }

  private startLeaving(): void {
    if (this.leaving()) return;

    this.leaving.set(true);
    this.clearTimers();
    this.removeTimer = setTimeout(() => this.done.emit(), FADE_DURATION_MS);
  }

  private clearTimers(): void {
    if (this.finishTimer !== null) {
      clearTimeout(this.finishTimer);
      this.finishTimer = null;
    }

    if (this.removeTimer !== null) {
      clearTimeout(this.removeTimer);
      this.removeTimer = null;
    }
  }
}
