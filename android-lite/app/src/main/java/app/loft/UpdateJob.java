package app.loft;

import android.app.job.JobInfo;
import android.app.job.JobParameters;
import android.app.job.JobScheduler;
import android.app.job.JobService;
import android.content.ComponentName;
import android.content.Context;

/**
 * Looks for a new Loft Lite every 6 hours while the app isn't open, whenever there's a network,
 * and keeps doing so after the phone restarts. The work is Updater's.
 */
public final class UpdateJob extends JobService {
    static final int ID = 1;

    /** Ask Android to run the job every 6 hours, unless it already does. */
    static void schedule(Context context) {
        JobScheduler js = (JobScheduler) context.getSystemService(Context.JOB_SCHEDULER_SERVICE);
        if (js == null) return;
        for (JobInfo job : js.getAllPendingJobs()) if (job.getId() == ID) return;
        js.schedule(new JobInfo.Builder(ID, new ComponentName(context, UpdateJob.class))
            .setPeriodic(UpdateRules.EVERY)
            .setRequiredNetworkType(JobInfo.NETWORK_TYPE_ANY)
            .setPersisted(true)
            .build());
    }

    @Override
    public boolean onStartJob(final JobParameters params) {
        new Thread(new Runnable() {
            public void run() {
                try {
                    new Updater(UpdateJob.this).checkNow();
                } finally {
                    jobFinished(params, false);
                }
            }
        }, "loft-update-job").start();
        return true;  // still working, on that thread
    }

    @Override
    public boolean onStopJob(JobParameters params) {
        return true;  // stopped early (the network went): try again
    }
}
