#pragma once

#ifdef NORD_NATIVE_SCHEDULE
namespace nord::base {}
namespace ScheduleBase = nord::base;
#else
namespace cutefish::base {}
namespace ScheduleBase = cutefish::base;
#endif
