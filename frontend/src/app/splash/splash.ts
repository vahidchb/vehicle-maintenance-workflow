import { Component, EventEmitter, OnDestroy, OnInit, Output, signal } from '@angular/core';

const INTRO_DURATION_MS = 7800;
const FADE_DURATION_MS = 550;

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
  private fadeTimer: ReturnType<typeof setTimeout> | null = null;

  ngOnInit(): void {
    // Do not collapse the animation into its final frame. Reduced-motion
    // users can skip it with the visible button.
    this.finishTimer = setTimeout(() => this.close(), INTRO_DURATION_MS);
  }

  ngOnDestroy(): void {
    this.clearTimers();
  }

  skip(): void {
    this.close();
  }

  private close(): void {
    if (this.leaving()) return;

    this.leaving.set(true);
    this.clearTimers();
    this.fadeTimer = setTimeout(() => this.done.emit(), FADE_DURATION_MS);
  }

  private clearTimers(): void {
    if (this.finishTimer !== null) {
      clearTimeout(this.finishTimer);
      this.finishTimer = null;
    }
    if (this.fadeTimer !== null) {
      clearTimeout(this.fadeTimer);
      this.fadeTimer = null;
    }
  }
}
