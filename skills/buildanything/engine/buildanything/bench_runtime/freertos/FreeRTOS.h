/* FreeRTOS on the bench: the types and constants ESP32 Arduino firmware uses, on the bench's simulated 1 ms tick.
   Tasks themselves are in task.h; queues, semaphores and timers are not modelled yet. */
#pragma once
#include <stdint.h>
#include <stddef.h>

typedef int BaseType_t;
typedef unsigned int UBaseType_t;
typedef uint32_t TickType_t;
typedef void (*TaskFunction_t)(void*);
typedef void* TaskHandle_t;

#define pdFALSE 0
#define pdTRUE 1
#define pdFAIL 0
#define pdPASS 1
#define configTICK_RATE_HZ 1000
#define portTICK_PERIOD_MS 1
#define portTICK_RATE_MS portTICK_PERIOD_MS
#define portMAX_DELAY ((TickType_t)0xffffffffUL)
#define pdMS_TO_TICKS(ms) ((TickType_t)(ms))
#define pdTICKS_TO_MS(ticks) ((uint32_t)(ticks))
#define tskIDLE_PRIORITY 0
#define tskNO_AFFINITY 0x7fffffff
#define configMAX_PRIORITIES 25
