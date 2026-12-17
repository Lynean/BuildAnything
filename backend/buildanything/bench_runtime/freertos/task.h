/* FreeRTOS tasks on the bench: each task runs one at a time with the sketch, on the bench's simulated clock.
   A task runs until it waits (vTaskDelay, delay, taskYIELD) or ends; it never runs alongside loop(), so the
   bench stays repeatable. A task that spins without waiting holds the bench, as it would starve a real core. */
#pragma once
#include "FreeRTOS.h"

BaseType_t xTaskCreate(TaskFunction_t code, const char* name, uint32_t stack, void* param, UBaseType_t priority, TaskHandle_t* handle);
BaseType_t xTaskCreatePinnedToCore(TaskFunction_t code, const char* name, uint32_t stack, void* param, UBaseType_t priority, TaskHandle_t* handle, BaseType_t core);
void vTaskDelete(TaskHandle_t task);
void vTaskDelay(TickType_t ticks);
void vTaskDelayUntil(TickType_t* previous, TickType_t increment);
TickType_t xTaskGetTickCount(void);
TaskHandle_t xTaskGetCurrentTaskHandle(void);
void taskYIELD(void);
